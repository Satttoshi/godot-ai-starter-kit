"""Give a prop a collision body, so characters and physics objects bump into it.

    python collision.py --id couch [--collision trimesh|convex|none]

Godot builds collision at import time from a hint at the end of the mesh node's
name inside the GLB: "-col" = exact shape (trimesh), "-convcol" = one simple
convex hull. This script only renames that node (mesh and textures are left
untouched) and remembers the choice in the manifest. The imported scene then
contains  <mesh> > StaticBody3D > CollisionShape3D.  make_asset.py calls this
for every prop; run it by hand to change an existing one (no GPU, no Blender).
"""
from __future__ import annotations

import argparse
import json
import os
import struct
from pathlib import Path

import manifest as mf
from common import PipelineError, load_config, log, project_path, run_main

HINTS = {"trimesh": "-col", "convex": "-convcol", "none": ""}
ALL_HINTS = ("-convcolonly", "-colonly", "-convcol", "-col")  # anything Godot would read as a collision hint


def _strip(name: str) -> str:
    for h in ALL_HINTS:
        if name.endswith(h):
            return name[: -len(h)]
    return name


def read_mode(glb: Path) -> str:
    """Which collision the GLB currently asks for."""
    gltf, _ = _read(glb)
    names = [n.get("name", "") for n in gltf.get("nodes", []) if "mesh" in n]
    for mode in ("convex", "trimesh"):
        if names and all(n.endswith(HINTS[mode]) for n in names):
            return mode
    return "none"


def _read(glb: Path) -> tuple[dict, bytes]:
    data = glb.read_bytes()
    if data[:4] != b"glTF" or data[16:20] != b"JSON":
        raise PipelineError(f"{glb} is not a binary glTF file.", "Re-create it with make_asset.py --from-raw.")
    n = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + n]), data[20 + n:]


def set_collision(glb: Path, mode: str, base_name: str | None = None) -> int:
    """Rename the mesh nodes in the GLB so Godot generates `mode` collision. Returns how many nodes it marked."""
    if mode not in HINTS:
        raise PipelineError(f"Unknown collision type '{mode}'.", "Use trimesh, convex or none.")
    gltf, rest = _read(glb)
    mesh_nodes = [n for n in gltf.get("nodes", []) if "mesh" in n]
    if not mesh_nodes:
        raise PipelineError(f"{glb} has no mesh to put collision on.", "Re-create it with make_asset.py --from-raw.")
    for i, node in enumerate(mesh_nodes):
        base = (base_name if len(mesh_nodes) == 1 else f"{base_name}_{i}") if base_name else _strip(node.get("name", "mesh"))
        node["name"] = base + HINTS[mode]
    js = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    js += b" " * (-len(js) % 4)
    out = b"glTF" + struct.pack("<II", 2, 12 + 8 + len(js) + len(rest)) + struct.pack("<I", len(js)) + b"JSON" + js + rest
    tmp = glb.with_suffix(".glb.tmp")
    tmp.write_bytes(out)
    os.replace(tmp, glb)
    return len(mesh_nodes)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True)
    ap.add_argument("--collision", choices=sorted(HINTS), help="default: the asset's remembered choice, else config default")
    a = ap.parse_args()
    cfg = load_config()
    entry = mf.get(mf.load(), a.id)
    if entry is None:
        raise PipelineError(f"No asset with id '{a.id}' in the manifest.", "Run: python manifest.py list")
    mode = a.collision or entry.get("collision") or cfg["defaults"]["collision"]
    glb = project_path(cfg["props_dir"]) / a.id / f"{a.id}.glb"
    if not glb.exists():
        raise PipelineError(f"{glb} doesn't exist.", "Generate the prop first with make_asset.py.")
    set_collision(glb, mode, a.id)
    mf.upsert(a.id, collision=mode)
    log(f"{a.id}: collision -> {mode}. Godot re-imports the prop the next time the editor window is focused.")


if __name__ == "__main__":
    run_main(main)
