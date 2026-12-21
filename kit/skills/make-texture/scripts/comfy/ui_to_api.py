"""Convert a ComfyUI editor ("UI format") workflow into the API prompt format.

Widget values are mapped to input names using the live /object_info of the
running ComfyUI, so node definitions are never guessed. Supports subgraphs
(flattened to "outer:inner" ids, like the ComfyUI frontend), Reroute nodes,
legacy PrimitiveNode, dynamic combos ("name.sub" keys), and muted nodes.
"""
from __future__ import annotations

from common import PipelineError

UI_ONLY = {"Note", "MarkdownNote", "Reroute", "PrimitiveNode", "Label (rgthree)"}
WIDGET_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO", "COLOR", "COMFY_DYNAMICCOMBO_V3", "LOAD_3D"}
MODE_MUTED, MODE_BYPASS = 2, 4


def _ordered_inputs(defn: dict):
    order = defn.get("input_order") or {}
    for section in ("required", "optional"):
        specs = defn.get("input", {}).get(section, {}) or {}
        for name in order.get(section) or list(specs.keys()):
            if name in specs:
                yield name, specs[name]


def _is_widget(spec) -> bool:
    t = spec[0]
    opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if isinstance(t, list):
        return True
    if opts.get("forceInput"):
        return False
    return t in WIDGET_TYPES


def _map_widgets(node_type: str, defn: dict, values) -> dict:
    out = {}
    if isinstance(values, dict):  # some nodes store widgets by name
        for name, spec in _ordered_inputs(defn):
            if name in values and _is_widget(spec):
                out[name] = values[name]
        return out
    vals = list(values or [])
    i = 0

    def take():
        nonlocal i
        if i >= len(vals):
            raise IndexError
        v = vals[i]
        i += 1
        return v

    def consume(name, spec, prefix=""):
        opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
        key = prefix + name
        out[key] = take()
        if spec[0] in ("INT", "FLOAT") and opts.get("control_after_generate"):
            take()  # the frontend's "fixed/randomize" control widget
        if any(k.endswith("_upload") and v for k, v in opts.items()):
            take()  # upload button widget value
        if spec[0] == "COMFY_DYNAMICCOMBO_V3":
            chosen = next((o for o in opts.get("options", []) if o.get("key") == out[key]), None)
            if chosen:
                for sec in ("required", "optional"):
                    for sub, sub_spec in (chosen.get("inputs", {}).get(sec) or {}).items():
                        if _is_widget(sub_spec):
                            consume(sub, sub_spec, key + ".")

    try:
        for name, spec in _ordered_inputs(defn):
            if _is_widget(spec):
                consume(name, spec)
    except IndexError:
        pass  # fewer stored values than widgets: remaining inputs keep defaults
    return out


class _Ctx:
    def __init__(self, graph, subgraphs, prefix="", parent=None, sg=None):
        self.nodes = {n["id"]: n for n in graph["nodes"]}
        self.links = {}
        for l in graph.get("links", []):
            if isinstance(l, dict):
                self.links[l["id"]] = (l["origin_id"], l["origin_slot"])
            else:
                self.links[l[0]] = (l[1], l[2])
        self.subgraphs = subgraphs
        self.prefix = prefix
        self.parent = parent  # (ctx, outer_node)
        self.sg = sg

    def child(self, node):
        sg = self.subgraphs[node["type"]]
        return _Ctx(sg, self.subgraphs, f"{self.prefix}{node['id']}:", (self, node), sg)


def convert(ui: dict, object_info: dict) -> dict:
    subgraphs = {s["id"]: s for s in (ui.get("definitions") or {}).get("subgraphs", [])}
    api: dict = {}

    def resolve(ctx: _Ctx, link_id):
        """-> ('link', api_id, slot) | ('value', v) | None"""
        if link_id not in ctx.links:
            return None
        o, slot = ctx.links[link_id]
        if o == -10:  # subgraph input
            octx, onode = ctx.parent
            name = ctx.sg["inputs"][slot]["name"]
            inp = next((x for x in onode.get("inputs", []) if x.get("name") == name), None)
            if inp and inp.get("link") is not None:
                return resolve(octx, inp["link"])
            widget_inputs = [x for x in onode.get("inputs", []) if x.get("widget")]
            wv = onode.get("widgets_values")
            if isinstance(wv, list) and len(wv) == len(widget_inputs) and inp in widget_inputs:
                return ("value", wv[widget_inputs.index(inp)])
            return None
        node = ctx.nodes.get(o)
        if node is None:
            return None
        t = node["type"]
        if t in subgraphs:
            c = ctx.child(node)
            ids = c.sg["outputs"][slot].get("linkIds") or []
            return resolve(c, ids[0]) if ids else None
        if t == "Reroute":
            inp = (node.get("inputs") or [{}])[0]
            return resolve(ctx, inp.get("link")) if inp.get("link") is not None else None
        if t == "PrimitiveNode":
            return ("value", (node.get("widgets_values") or [None])[0])
        if node.get("mode") == MODE_BYPASS:
            raise PipelineError(f"The template has a bypassed node ({t}, id {o}); bypass is not supported.",
                                "Un-bypass or delete that node in ComfyUI, export the workflow, and pass it with --template.")
        return ("link", f"{ctx.prefix}{o}", slot)

    def emit(ctx: _Ctx):
        for node in ctx.nodes.values():
            t = node["type"]
            if t in subgraphs:
                if node.get("mode") in (MODE_MUTED, MODE_BYPASS):
                    continue
                emit(ctx.child(node))
                continue
            if t in UI_ONLY or node.get("mode") in (MODE_MUTED, MODE_BYPASS):
                continue
            if t not in object_info:
                raise PipelineError(f"ComfyUI has no node type '{t}' (used by the template).",
                                    "A custom node or ComfyUI update is missing. Update ComfyUI / install "
                                    "missing nodes via ComfyUI Manager, then rebuild.")
            inputs = _map_widgets(t, object_info[t], node.get("widgets_values"))
            for inp in node.get("inputs") or []:
                if inp.get("link") is None:
                    continue
                r = resolve(ctx, inp["link"])
                if r is None:
                    continue
                inputs[inp["name"]] = [r[1], r[2]] if r[0] == "link" else r[1]
            api[f"{ctx.prefix}{node['id']}"] = {
                "class_type": t, "inputs": inputs,
                "_meta": {"title": node.get("title") or object_info[t].get("display_name") or t}}

    emit(_Ctx(ui, subgraphs))
    return api


def upstream(api: dict, roots) -> set:
    keep, stack = set(), [str(r) for r in roots]
    while stack:
        nid = stack.pop()
        if nid in keep or nid not in api:
            continue
        keep.add(nid)
        for v in api[nid]["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                stack.append(v[0])
    return keep


def prune(api: dict, roots) -> dict:
    keep = upstream(api, roots)
    return {k: v for k, v in api.items() if k in keep}


def find(api: dict, class_type: str, title: str | None = None) -> list[str]:
    return [k for k, v in api.items() if v["class_type"] == class_type
            and (title is None or v.get("_meta", {}).get("title") == title)]


def find_one(api: dict, class_type: str, what: str, title: str | None = None) -> str:
    hits = find(api, class_type, title)
    if len(hits) != 1:
        raise PipelineError(f"Expected exactly one {class_type} node ({what}) in the template, found {len(hits)}.",
                            "The ComfyUI template changed shape; the build_workflows.py edits need updating.")
    return hits[0]


def consumers(api: dict, nid: str):
    for k, v in api.items():
        for name, val in v["inputs"].items():
            if isinstance(val, list) and len(val) == 2 and val[0] == nid:
                yield k, name, val[1]
