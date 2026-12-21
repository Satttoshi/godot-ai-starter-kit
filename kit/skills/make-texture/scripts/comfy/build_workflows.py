"""Build the frozen picture workflow make-texture runs (written to ~/.claude/godot-kit/comfy-workflows/), from ComfyUI's built-in
templates, using the live node definitions of the running ComfyUI.

Run this once, and again whenever ComfyUI is updated and a run complains about
missing nodes. Writes workflows/<name>.api.json (loadable in the ComfyUI UI by
drag-and-drop, for inspection) and workflows/<name>.meta.json (which node
fields the scripts fill in).

    python build_workflows.py [--t2i-template FILE] [--model-template FILE]
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from common import Comfy, PipelineError, WORKFLOWS_DIR, find_template, load_config, log, run_main
from ui_to_api import consumers, convert, find, find_one, prune


def validate_values(api: dict, oi: dict, skip=()):
    """Check that every combo value (mostly model file names) exists in this ComfyUI."""
    problems = []
    for nid, node in api.items():
        defn = oi[node["class_type"]]
        for sec in ("required", "optional"):
            for name, spec in (defn["input"].get(sec) or {}).items():
                if name not in node["inputs"] or not isinstance(spec[0], list) or [nid, name] in skip:
                    continue
                v = node["inputs"][name]
                if isinstance(v, list):
                    continue
                if spec[0] and v not in spec[0]:
                    problems.append(f"{node['class_type']} '{name}' = '{v}' (available: {', '.join(map(str, spec[0][:6]))})")
    if problems:
        raise PipelineError("The workflow needs files ComfyUI doesn't have:\n  - " + "\n  - ".join(problems),
                            "Download the missing model files into D:\\Comfy\\models\\<folder>, press R in "
                            "ComfyUI (or restart it), then run build_workflows.py again.")


def build_t2i(ui: dict, oi: dict):
    api = convert(ui, oi)
    save = find_one(api, "SaveImage", "image output")
    api[save]["inputs"]["filename_prefix"] = "make-asset/img"
    api = prune(api, [save])
    text = find_one(api, "CLIPTextEncode", "prompt text")
    latent = find_one(api, "EmptySD3LatentImage", "image size")
    sampler = find_one(api, "KSampler", "sampler")
    api[text]["inputs"]["text"] = ""
    meta = {"patch": {"prompt": [text, "text"], "width": [latent, "width"], "height": [latent, "height"],
                      "seeds": [[sampler, "seed"]]},
            "output": save}
    return api, meta


def build_img2model(ui: dict, oi: dict):
    api = convert(ui, oi)
    # 1. Choose TRELLIS.2: set the model-switch boolean and resolve its switches statically,
    #    so the Pixal3D/MoGe branch is removed entirely (never loaded into VRAM).
    bools = find(api, "PrimitiveBoolean")
    switch_bool = None
    for b in bools:
        if any(api[c]["class_type"] == "ComfySwitchNode" for c, _, _ in consumers(api, b)):
            switch_bool = b
    if switch_bool is None:
        raise PipelineError("Couldn't find the Pixal3D/TRELLIS.2 switch in the 3D template.",
                            "The template changed; build_workflows.py needs updating.")
    for sw in [c for c, name, _ in consumers(api, switch_bool) if api[c]["class_type"] == "ComfySwitchNode"]:
        src = api[sw]["inputs"].get("on_true")
        if not isinstance(src, list):
            raise PipelineError("A model switch has no TRELLIS.2 input connected.", "Template changed; update build_workflows.py.")
        for c, name, slot in list(consumers(api, sw)):
            api[c]["inputs"][name] = src
        del api[sw]
    del api[switch_bool]
    # 2. Replace the editor-only 3D save/preview nodes with a plain SaveGLB of the final textured mesh.
    saves = find(api, "Save3DAdvanced")
    if len(saves) != 1:
        raise PipelineError(f"Expected one Save3DAdvanced node in the 3D template, found {len(saves)}.",
                            "Template changed; update build_workflows.py.")
    to_file = api[saves[0]]["inputs"]["model_3d"][0]
    if api[to_file]["class_type"] != "MeshToFile3D":
        raise PipelineError("The 3D template's save node isn't fed by MeshToFile3D.", "Template changed; update build_workflows.py.")
    final_mesh = api[to_file]["inputs"]["mesh"]
    for nid in find(api, "Save3DAdvanced") + find(api, "Preview3DAdvanced"):
        del api[nid]
    api["9001"] = {"class_type": "SaveGLB", "inputs": {"mesh": final_mesh, "filename_prefix": "make-asset/model"},
                   "_meta": {"title": "make-asset GLB output"}}
    api = prune(api, ["9001"])
    if find(api, "UNETLoader") and any("pixal" in api[n]["inputs"].get("unet_name", "").lower() for n in find(api, "UNETLoader")):
        raise PipelineError("Pixal3D is still in the workflow after switching.", "Template changed; update build_workflows.py.")
    load = find_one(api, "LoadImage", "input image")
    decimate = find_one(api, "DecimateMesh", "triangle reduction")
    tex = find_one(api, "PrimitiveInt", "texture resolution", title="Texture Resolution")
    seeds = [[k, "seed"] for k in find(api, "KSampler")]
    meta = {"patch": {"image": [load, "image"], "decimate": [decimate, "target_face_count"],
                      "texture_size": [tex, "value"], "seeds": seeds},
            "output": "9001"}
    return api, meta


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--t2i-template", help="UI-format workflow file to use instead of the built-in template")
    ap.add_argument("--model-template", help="UI-format workflow file to use instead of the built-in template")
    a = ap.parse_args()
    cfg = load_config()
    comfy = Comfy(cfg["comfy_url"])
    stats = comfy.ping()
    log(f"ComfyUI {stats['system'].get('comfyui_version')} reachable; reading node definitions...")
    oi = comfy.object_info()
    WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
    jobs = [("t2i", a.t2i_template, build_t2i)]  # make-texture only needs the picture workflow
    for name, override, fn in jobs:
        path = Path(override) if override else find_template(cfg, cfg["templates"][name])
        raw = path.read_bytes()
        api, meta = fn(json.loads(raw), oi)
        validate_values(api, oi, skip=[v for v in meta["patch"].values() if isinstance(v[0], str)])
        meta.update({"source_template": str(path), "source_sha1": hashlib.sha1(raw).hexdigest(),
                     "comfyui_version": stats["system"].get("comfyui_version"),
                     "node_types": sorted({n["class_type"] for n in api.values()})})
        for suffix, data in ((".api.json", api), (".meta.json", meta)):
            (WORKFLOWS_DIR / f"{name}{suffix}").write_text(json.dumps(data, indent=1) + "\n",
                                                          encoding="utf-8", newline="\n")
        log(f"Built {name}: {len(api)} nodes from {path.name}")
    return 0


if __name__ == "__main__":
    run_main(main)
