"""Check that Godot loads a model, and measure it.

    python godot_check.py --path assets/props/oil_barrel/oil_barrel.glb [--height 0.9] [--tris 4000] [--collision trimesh]
    python godot_check.py --path assets/characters/jogger/anims/walk.glb        (an animation library)

If the Godot editor has the project open, nothing is imported here (a second Godot importing next to the open
editor can break the import cache and the MCP connection): the file is read through Godot's glTF importer, and
the editor imports it itself the next time its window is focused. Otherwise a headless import runs first.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from common import PROJECT_DIR, SCRIPTS_DIR, PipelineError, editor_open, load_config, log, run_godot, run_main

SHAPES = {"trimesh": "ConcavePolygonShape3D", "convex": "ConvexPolygonShape3D", "none": None}


def measure(cfg: dict, path: Path, library: bool = False) -> dict:
    path = path.resolve()
    rel = path.relative_to(PROJECT_DIR).as_posix()
    res = "res://" + rel
    extra = []
    if editor_open():
        if library:
            log("Godot editor is open: the animation library is imported by the editor when you switch to it; "
                "check it there (or re-run this with the editor closed).")
            return {"skipped": "editor open"}
        log("Godot editor is open: reading the file read-only; the editor imports it when you next switch to it.")
        extra = ["--gltf"]
    else:
        log("Importing in headless Godot ...")
        out = run_godot(cfg, ["--import"], timeout=900)
        imp = path.with_name(path.name + ".import")
        if not imp.exists() or "valid=false" in imp.read_text(encoding="utf-8", errors="replace"):
            raise PipelineError(f"Godot did not import {res}.", "Godot's output:\n" + "\n".join(out.splitlines()[-25:]))
    out = run_godot(cfg, ["--script", str(SCRIPTS_DIR / "godot_check.gd"), "--", res, *extra], timeout=180)
    m = re.search(r"CHECK_OK (\{.*\})", out)
    if not m:
        raise PipelineError(f"Godot couldn't load {res}.", "Godot's output:\n" + "\n".join(out.splitlines()[-25:]))
    info = json.loads(m.group(1))
    info["read_only"] = bool(extra)
    info["errors"] = [l for l in out.splitlines() if l.startswith("ERROR") or "SCRIPT ERROR" in l]
    return info


def check_prop(cfg, path: Path, height=None, tris=None, collision=None) -> dict:
    info = measure(cfg, path)
    problems = []
    if info["meshes"] == 0 or info["triangles"] == 0:
        problems.append("the scene has no visible mesh")
    if abs(info["aabb_min"][1]) > 0.01:
        problems.append(f"bottom is at y={info['aabb_min'][1]:.3f} instead of 0 (it won't sit on the floor)")
    if height and abs(info["aabb_size"][1] - height) > 0.02 * height + 0.005:
        problems.append(f"height is {info['aabb_size'][1]:.3f} m, expected {height} m")
    if tris and info["triangles"] > tris * 1.02:
        problems.append(f"{info['triangles']} triangles, over the budget of {tris}")
    if collision and not info["read_only"]:
        want = SHAPES[collision]
        if info["collision_shapes"] != ([want] * info["meshes"] if want else []):  # one body per mesh
            problems.append(f"expected {want or 'no'} collision but Godot built {info['collision_shapes'] or 'none'}")
    if problems:
        raise PipelineError("Godot loaded the prop but it's wrong: " + "; ".join(problems) + ".",
                            "Re-run finish_prop.py on the same download; if it stays wrong, log it in the wip file.")
    log(f"Godot OK: {info['triangles']} triangles, size {['%.3f' % v for v in info['aabb_size']]} m (x,y,z)")
    return info


def check_character(cfg, path: Path, height=None) -> dict:
    info = measure(cfg, path)
    problems = []
    if not info["skeletons"]:
        problems.append("it has no skeleton (Skeleton3D): it isn't rigged")
    if info["skinned_meshes"] == 0:
        problems.append("no mesh is bound to the skeleton")
    if abs(info["aabb_min"][1]) > 0.05 * max(info["aabb_size"][1], 0.1):
        problems.append(f"feet are at y={info['aabb_min'][1]:.3f} instead of 0")
    if height and abs(info["aabb_size"][1] - height) > 0.1 * height:
        problems.append(f"height is {info['aabb_size'][1]:.2f} m, expected about {height} m")
    if problems:
        raise PipelineError("Godot loaded the character but it's wrong: " + "; ".join(problems) + ".",
                            "Download the rigged model again (download_model on the rig task); if it stays wrong, re-rig.")
    log(f"Godot OK: {info['triangles']} triangles, {info['skeletons'][0]['bones']} bones, "
        f"height {info['aabb_size'][1]:.2f} m, animations in the file: {info['animations'] or 'none'}")
    return info


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--path", required=True)
    ap.add_argument("--height", type=float)
    ap.add_argument("--tris", type=int)
    ap.add_argument("--collision", choices=sorted(SHAPES))
    ap.add_argument("--library", action="store_true", help="the file is imported as an animation library")
    a = ap.parse_args()
    p = Path(a.path)
    p = p if p.is_absolute() else PROJECT_DIR / p
    cfg = load_config()
    info = measure(cfg, p, a.library) if a.library or not (a.height or a.tris or a.collision) else \
        check_prop(cfg, p, a.height, a.tris, a.collision)
    print(json.dumps(info, indent=1))


if __name__ == "__main__":
    run_main(main)
