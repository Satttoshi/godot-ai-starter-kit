"""Read, measure and lightly edit binary glTF (.glb) files. Standard library only.

Only the JSON part is ever changed (node names, a wrapping root node, animation names); the mesh and texture
data are copied byte for byte, so nothing Meshy made is re-encoded.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

from common import PipelineError

IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]  # column-major, as glTF stores it


def read(p: Path) -> tuple[dict, bytes]:
    data = p.read_bytes()
    if data[:4] != b"glTF" or data[16:20] != b"JSON":
        raise PipelineError(f"{p.name} is not a binary glTF (.glb) file.", "Download it again with format glb.")
    n = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + n]), data[20 + n:]


def write(p: Path, gltf: dict, rest: bytes):
    js = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    js += b" " * (-len(js) % 4)
    out = b"glTF" + struct.pack("<II", 2, 12 + 8 + len(js) + len(rest)) + struct.pack("<I", len(js)) + b"JSON" + js + rest
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".glb.tmp")
    tmp.write_bytes(out)
    tmp.replace(p)


# ---------------------------------------------------------------- transforms (4x4, column-major lists)

def mul(a: list, b: list) -> list:
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4)]


def local_matrix(node: dict) -> list:
    if "matrix" in node:
        return [float(v) for v in node["matrix"]]
    tx, ty, tz = node.get("translation", [0, 0, 0])
    qx, qy, qz, qw = node.get("rotation", [0, 0, 0, 1])
    sx, sy, sz = node.get("scale", [1, 1, 1])
    r = [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy + qz * qw), 2 * (qx * qz - qy * qw),
         2 * (qx * qy - qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz + qx * qw),
         2 * (qx * qz + qy * qw), 2 * (qy * qz - qx * qw), 1 - 2 * (qx * qx + qy * qy)]
    return [r[0] * sx, r[1] * sx, r[2] * sx, 0, r[3] * sy, r[4] * sy, r[5] * sy, 0,
            r[6] * sz, r[7] * sz, r[8] * sz, 0, tx, ty, tz, 1]


def apply(m: list, v) -> tuple:
    x, y, z = v
    return (m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13],
            m[2] * x + m[6] * y + m[10] * z + m[14])


def scene_roots(gltf: dict) -> list[int]:
    scenes = gltf.get("scenes") or [{"nodes": list(range(len(gltf.get("nodes", []))))}]
    return scenes[gltf.get("scene", 0)].get("nodes", [])


def walk(gltf: dict):
    """(node index, world matrix) for every node of the default scene."""
    nodes = gltf.get("nodes", [])
    stack = [(i, IDENTITY) for i in scene_roots(gltf)]
    while stack:
        i, parent = stack.pop()
        m = mul(parent, local_matrix(nodes[i]))
        yield i, m
        stack += [(c, m) for c in nodes[i].get("children", [])]


def measure(gltf: dict) -> dict:
    """World bounding box (glTF axes: Y up, +Z front), triangle count and mesh node names."""
    lo, hi = [float("inf")] * 3, [float("-inf")] * 3
    tris, mesh_nodes = 0, []
    for i, m in walk(gltf):
        node = gltf["nodes"][i]
        if "mesh" not in node:
            continue
        mesh_nodes.append(i)
        for prim in gltf["meshes"][node["mesh"]].get("primitives", []):
            acc = gltf["accessors"][prim["attributes"]["POSITION"]]
            if prim.get("mode", 4) == 4:
                tris += (gltf["accessors"][prim["indices"]]["count"] if "indices" in prim else acc["count"]) // 3
            amin, amax = acc.get("min"), acc.get("max")
            if not amin or not amax:
                raise PipelineError("The model has no bounding box data (POSITION min/max).",
                                    "Download it again; if it stays like this, report it in the wip file.")
            for corner in ((x, y, z) for x in (amin[0], amax[0]) for y in (amin[1], amax[1]) for z in (amin[2], amax[2])):
                w = apply(m, corner)
                for k in range(3):
                    lo[k], hi[k] = min(lo[k], w[k]), max(hi[k], w[k])
    if not mesh_nodes:
        raise PipelineError("The model has no mesh.", "Download it again, or regenerate it.")
    size = [hi[k] - lo[k] for k in range(3)]
    return {"min": lo, "max": hi, "size": size, "triangles": tris, "mesh_nodes": mesh_nodes}


def wrap_root(gltf: dict, scale: float, offset: tuple) -> None:
    """Put the whole scene under one new root node that scales by `scale` and then moves by `offset`."""
    roots = scene_roots(gltf)
    gltf["nodes"].append({"name": "root", "scale": [scale] * 3, "translation": list(offset), "children": roots})
    idx = len(gltf["nodes"]) - 1
    if gltf.get("scenes"):
        gltf["scenes"][gltf.get("scene", 0)]["nodes"] = [idx]
    else:
        gltf["scenes"], gltf["scene"] = [{"nodes": [idx]}], 0
