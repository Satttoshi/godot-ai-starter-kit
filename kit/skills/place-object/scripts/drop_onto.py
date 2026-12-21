"""Find the height at which an object rests on a support, from the real meshes.

Reads a saved .tscn, collects the triangles of the object node and the support
node (following GLB and nested .tscn instances, with all transforms), then
lowers the object straight down until it touches. Bounding boxes are never used
for the height, so rims, recessed lids and uneven tops come out right.

Standard library only. Prints one JSON line starting with RESULT.

  python drop_onto.py --scene test_scene.tscn --object potted_plant --support oil_barrel
  python drop_onto.py --scene room.tscn --object Props/mug --support Props/desk --at=1.2,-0.4
  python drop_onto.py --scene room.tscn --object crate --surface-y 0
"""
from __future__ import annotations

import argparse
import json
import math
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))  # <kit>/lib
import gamekit  # noqa: E402

PROJECT_DIR = gamekit.project_dir()

IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)  # rows of a 3x4


class PlaceError(Exception):
    def __init__(self, what: str, hint: str = ""):
        super().__init__(what)
        self.what, self.hint = what, hint


# ---------- 3x4 transforms (row-major: r00 r01 r02 tx, r10 ...) ----------

def mul(a, b):
    """a * b: apply b first, then a."""
    out = []
    for i in range(3):
        ar = a[4 * i:4 * i + 4]
        for j in range(3):
            out.append(ar[0] * b[j] + ar[1] * b[4 + j] + ar[2] * b[8 + j])
        out.append(ar[0] * b[3] + ar[1] * b[7] + ar[2] * b[11] + ar[3])
    return tuple(out)


def apply(m, p):
    x, y, z = p
    return (m[0] * x + m[1] * y + m[2] * z + m[3],
            m[4] * x + m[5] * y + m[6] * z + m[7],
            m[8] * x + m[9] * y + m[10] * z + m[11])


def from_trs(t, q, s):
    x, y, z, w = q
    r = (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
         2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
         2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y))
    return (r[0] * s[0], r[1] * s[1], r[2] * s[2], t[0],
            r[3] * s[0], r[4] * s[1], r[5] * s[2], t[1],
            r[6] * s[0], r[7] * s[1], r[8] * s[2], t[2])


# ---------- GLB ----------

_glb_cache: dict = {}


def glb_triangles(path: Path):
    """Triangles of a .glb in its own root space, as a list of 3-tuples of points."""
    if path in _glb_cache:
        return _glb_cache[path]
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise PlaceError(f"{path.name} is not a binary glTF file.")
    jlen = struct.unpack_from("<I", data, 12)[0]
    gltf = json.loads(data[20:20 + jlen])
    blob = data[20 + jlen + 8:]
    if "KHR_draco_mesh_compression" in gltf.get("extensionsRequired", []):
        raise PlaceError(f"{path.name} uses Draco compression, which this script can't read.",
                         "Re-export the model without mesh compression.")

    def accessor(idx):
        a = gltf["accessors"][idx]
        bv = gltf["bufferViews"][a["bufferView"]]
        fmt = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}[a["componentType"]]
        n = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        size = struct.calcsize(fmt) * n
        stride = bv.get("byteStride") or size
        off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        if stride == size:
            flat = struct.unpack_from(f"<{a['count'] * n}{fmt}", blob, off)
            return [flat[i:i + n] for i in range(0, len(flat), n)] if n > 1 else list(flat)
        rows = [struct.unpack_from(f"<{n}{fmt}", blob, off + i * stride) for i in range(a["count"])]
        return rows if n > 1 else [r[0] for r in rows]

    tris = []

    def walk(ni, parent):
        node = gltf["nodes"][ni]
        if "matrix" in node:
            c = node["matrix"]  # column-major 4x4
            local = (c[0], c[4], c[8], c[12], c[1], c[5], c[9], c[13], c[2], c[6], c[10], c[14])
        else:
            local = from_trs(node.get("translation", (0, 0, 0)), node.get("rotation", (0, 0, 0, 1)),
                             node.get("scale", (1, 1, 1)))
        world = mul(parent, local)
        if "mesh" in node:
            for prim in gltf["meshes"][node["mesh"]]["primitives"]:
                if prim.get("mode", 4) != 4 or "POSITION" not in prim["attributes"]:
                    continue
                pts = [apply(world, p) for p in accessor(prim["attributes"]["POSITION"])]
                idx = accessor(prim["indices"]) if "indices" in prim else range(len(pts))
                idx = list(idx)
                tris.extend((pts[idx[i]], pts[idx[i + 1]], pts[idx[i + 2]])
                            for i in range(0, len(idx) - 2, 3))
        for child in node.get("children", []):
            walk(child, world)

    scene = gltf["scenes"][gltf.get("scene", 0)]
    for root in scene["nodes"]:
        walk(root, IDENTITY)
    _glb_cache[path] = tris
    return tris


# ---------- .tscn ----------

_HEADER = re.compile(r"^\[(\w+)(.*)\]\s*$")
_ATTR = re.compile(r'(\w+)=(?:"([^"]*)"|(\w+\("([^"]*)"\))|(\S+))')
_NUM = r"[-+0-9.eEinfa]+"


def _res_path(res: str) -> Path:
    if not res.startswith("res://"):
        raise PlaceError(f"Can't resolve resource path {res!r}.")
    return PROJECT_DIR / res[len("res://"):]


def parse_scene(path: Path):
    """Return (nodes, order): nodes maps a node path to {parent, local, instance}."""
    if not path.exists():
        raise PlaceError(f"Scene file not found: {path}", "Check the path and save the scene first.")
    ext, nodes, order, cur = {}, {}, [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        h = _HEADER.match(line)
        if h:
            kind, attrs = h.group(1), {}
            for m in _ATTR.finditer(h.group(2)):
                attrs[m.group(1)] = m.group(2) if m.group(2) is not None else (m.group(4) or m.group(5))
            cur = None
            if kind == "ext_resource":
                ext[attrs.get("id")] = attrs.get("path")
            elif kind == "node":
                parent = attrs.get("parent")
                if parent is None:
                    key = "."
                elif parent == ".":
                    key = attrs["name"]
                else:
                    key = parent + "/" + attrs["name"]
                cur = {"parent": parent, "local": IDENTITY, "instance": ext.get(attrs.get("instance"))}
                nodes[key] = cur
                order.append(key)
            continue
        if cur is None:
            continue
        if line.startswith("transform = Transform3D("):
            v = [float(x) for x in re.findall(_NUM, line.split("(", 1)[1].rsplit(")", 1)[0])]
            if len(v) == 12:
                cur["local"] = (v[0], v[1], v[2], v[9], v[3], v[4], v[5], v[10], v[6], v[7], v[8], v[11])
    return nodes, order


def node_world(nodes, key):
    node = nodes[key]
    if node["parent"] is None:
        return node["local"]
    parent = nodes.get(node["parent"])
    if parent is None:
        # Parent lives inside an instanced scene (editable children); its transform is unknown here.
        raise PlaceError(f"Can't work out the transform of {key!r}: its parent is inside an instanced scene.",
                         "Move the node directly under a node of this scene.")
    return mul(node_world(nodes, node["parent"]), node["local"])


def scene_triangles(path: Path, base=IDENTITY, subtree: str | None = None, depth=0):
    """World-space triangles of every GLB under `subtree` (or the whole scene)."""
    if depth > 8:
        raise PlaceError("Scenes are nested too deeply (or instance each other in a loop).")
    nodes, order = parse_scene(path)
    tris = []
    for key in order:
        if subtree not in (None, ".") and key != subtree and not key.startswith(subtree + "/"):
            continue
        inst = nodes[key]["instance"]
        if not inst:
            continue
        world = mul(base, node_world(nodes, key))
        if inst.lower().endswith((".glb", ".gltf")):
            tris.extend(tuple(apply(world, p) for p in t) for t in glb_triangles(_res_path(inst)))
        elif inst.lower().endswith(".tscn"):
            # The instanced scene's own root transform is replaced by this node's transform.
            sub_nodes, _ = parse_scene(_res_path(inst))
            if sub_nodes["."]["local"] != IDENTITY:
                raise PlaceError(f"{inst} has a transform on its root node, which this script doesn't handle.",
                                 "Reset the root node's transform in that scene.")
            tris.extend(scene_triangles(_res_path(inst), world, None, depth + 1))
    return tris, nodes


# ---------- drop test ----------

class Grid:
    def __init__(self, x0, z0, x1, z1, cell):
        self.x0, self.z0, self.cell = x0, z0, cell
        self.nx = max(1, math.ceil((x1 - x0) / cell))
        self.nz = max(1, math.ceil((z1 - z0) / cell))

    def new(self):
        return [None] * (self.nx * self.nz)

    def centre(self, i):
        return (self.x0 + (i % self.nx + 0.5) * self.cell, self.z0 + (i // self.nx + 0.5) * self.cell)

    def raster(self, tris, field, pick, y_max=None):
        """Sample triangle heights at cell centres; `pick` is min (underside) or max (top)."""
        c, nx, nz, x0, z0 = self.cell, self.nx, self.nz, self.x0, self.z0

        def put(ix, iz, y):
            if 0 <= ix < nx and 0 <= iz < nz and (y_max is None or y <= y_max):
                i = iz * nx + ix
                field[i] = y if field[i] is None else pick(field[i], y)

        for a, b, d in tris:
            lo_x, hi_x = min(a[0], b[0], d[0]), max(a[0], b[0], d[0])
            lo_z, hi_z = min(a[2], b[2], d[2]), max(a[2], b[2], d[2])
            if hi_x < x0 or lo_x > x0 + nx * c or hi_z < z0 or lo_z > z0 + nz * c:
                continue
            for p in (a, b, d):
                put(int((p[0] - x0) // c), int((p[2] - z0) // c), p[1])
            det = (b[2] - d[2]) * (a[0] - d[0]) + (d[0] - b[0]) * (a[2] - d[2])
            if abs(det) < 1e-12:
                continue  # edge-on triangle: its corners are enough
            ix0, ix1 = max(0, int((lo_x - x0) // c)), min(nx - 1, int((hi_x - x0) // c))
            iz0, iz1 = max(0, int((lo_z - z0) // c)), min(nz - 1, int((hi_z - z0) // c))
            for iz in range(iz0, iz1 + 1):
                pz = z0 + (iz + 0.5) * c
                for ix in range(ix0, ix1 + 1):
                    px = x0 + (ix + 0.5) * c
                    u = ((b[2] - d[2]) * (px - d[0]) + (d[0] - b[0]) * (pz - d[2])) / det
                    v = ((d[2] - a[2]) * (px - d[0]) + (a[0] - d[0]) * (pz - d[2])) / det
                    w = 1 - u - v
                    if u >= -1e-9 and v >= -1e-9 and w >= -1e-9:
                        put(ix, iz, u * a[1] + v * b[1] + w * d[1])


def hull(points):
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and ((h[-1][0] - h[-2][0]) * (p[1] - h[-2][1])
                                   - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0])) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]

    return half(pts) + half(reversed(pts))


def inside(poly, p):
    if len(poly) < 3:
        return False
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        if (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) < 0:
            return False
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scene", required=True, help="saved .tscn, relative to the project or absolute")
    ap.add_argument("--object", required=True, help="node path of the object to place (as in the scene tree)")
    ap.add_argument("--support", help="node path of the thing it should rest on")
    ap.add_argument("--surface-y", type=float, help="flat surface height instead of --support (floor, box mesh)")
    ap.add_argument("--at", help="world X,Z for the object's origin, written --at=X,Z so negative "
                                 "numbers work (default: centre of the support, "
                                 "or the object's current spot with --surface-y)")
    ap.add_argument("--below", type=float, help="ignore support geometry above this world height "
                                                "(to land on a lower shelf)")
    ap.add_argument("--cell", type=float, default=0.004, help="sampling grid size in metres")
    args = ap.parse_args()
    if (args.support is None) == (args.surface_y is None):
        raise PlaceError("Give exactly one of --support or --surface-y.")

    scene = Path(args.scene.replace("res://", ""))
    scene = scene if scene.is_absolute() else PROJECT_DIR / scene
    prop_key = args.object.removeprefix("./")
    prop, nodes = scene_triangles(scene, subtree=prop_key)
    if prop_key not in nodes:
        raise PlaceError(f"No node {args.object!r} in {scene.name}.",
                         "Use the path from the scene tree, e.g. Props/mug, and save the scene first.")
    if not prop:
        raise PlaceError(f"{args.object!r} has no imported model under it, so there is nothing to measure.")
    origin = apply(node_world(nodes, prop_key), (0.0, 0.0, 0.0))

    support = None
    if args.support:
        sup_key = args.support.removeprefix("./")
        support, _ = scene_triangles(scene, subtree=sup_key)
        if sup_key not in nodes:
            raise PlaceError(f"No node {args.support!r} in {scene.name}.")
        if not support:
            raise PlaceError(f"{args.support!r} has no imported model under it.",
                             "For floors and box meshes pass their top height with --surface-y.")
        if sup_key == prop_key or sup_key.startswith(prop_key + "/"):
            raise PlaceError("The object and the support are the same node.")

    if args.at:
        try:
            ax, az = (float(v) for v in args.at.split(","))
        except ValueError:
            raise PlaceError("--at needs two numbers: X,Z") from None
    elif support:
        xs = [p[0] for t in support for p in t]
        zs = [p[2] for t in support for p in t]
        ax, az = (min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2
    else:
        ax, az = origin[0], origin[2]

    dx, dz = ax - origin[0], az - origin[2]
    prop = [tuple((p[0] + dx, p[1], p[2] + dz) for p in t) for t in prop]
    xs = [p[0] for t in prop for p in t]
    zs = [p[2] for t in prop for p in t]
    grid = Grid(min(xs), min(zs), max(xs), max(zs), args.cell)

    under = grid.new()
    grid.raster(prop, under, min)
    top = grid.new()
    if support:
        grid.raster(support, top, max, args.below)
    else:
        top = [args.surface_y] * len(top)

    both = [i for i in range(len(under)) if under[i] is not None and top[i] is not None]
    if not both:
        raise PlaceError("The object isn't above the support at that spot.",
                         "Pick an --at position on top of the support"
                         + (" or raise --below." if args.below is not None else "."))
    lift = max(top[i] - under[i] for i in both)

    # How well does it sit? Look at the object's base (lowest centimetre).
    low = min(u for u in under if u is not None)
    base = [i for i, u in enumerate(under) if u is not None and u <= low + 0.01]
    # Support more than 5 cm below the base (e.g. the side wall of a barrel) counts as "nothing there".
    base_on = [i for i in base if top[i] is not None and under[i] + lift - top[i] <= 0.05]
    gaps = [under[i] + lift - top[i] for i in base_on]
    contact = [grid.centre(i) for i in both if under[i] + lift - top[i] <= 0.002]
    foot = [grid.centre(i) for i, u in enumerate(under) if u is not None]
    centre = (sum(p[0] for p in foot) / len(foot), sum(p[1] for p in foot) / len(foot))

    warnings = []
    overhang = 1 - len(base_on) / len(base)
    if overhang > 0.15:
        warnings.append(f"{overhang:.0%} of the object's base hangs over the edge of the support.")
    if gaps and max(gaps) > 0.01:
        warnings.append(f"The base isn't flat on the surface: gap of up to {max(gaps) * 100:.1f} cm "
                        "(it is resting on a raised edge or an uneven top).")
    if not inside(hull(contact), centre):
        warnings.append("The object's middle is not over its contact area, so it would tip in real life.")

    result = {
        "object": args.object,
        "global_position": [round(ax, 4), round(origin[1] + lift, 4), round(az, 4)],
        "moved_by": [round(dx, 4), round(lift, 4), round(dz, 4)],
        "support_height_under_base": [round(min(top[i] for i in base_on), 4),
                                      round(max(top[i] for i in base_on), 4)] if base_on else None,
        "lowest_point_y": round(low + lift, 4),
        "warnings": warnings,
    }
    print("RESULT " + json.dumps(result))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except PlaceError as e:
        print("FAILED: " + e.what)
        if e.hint:
            print("TRY:    " + e.hint)
        sys.exit(2)
