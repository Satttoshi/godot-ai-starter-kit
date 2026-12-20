"""Stage 4: make sure Godot imports a prop GLB cleanly and it loads as a scene.

    python godot_check.py --glb assets/props/wooden_stool/wooden_stool.glb [--height 0.45]

If the Godot editor has the project open, the editor imports the new file itself
the next time its window is focused (running a second headless import at the same
time could corrupt the import cache), so this doesn't import or wait: it reads
the GLB directly. Otherwise it runs a headless import first.
Either way it then checks size, origin and triangle count headless.
"""
from __future__ import annotations

import argparse
import json
import re
import socket
import subprocess
import time
from pathlib import Path

from collision import read_mode
from common import PROJECT_DIR, SCRIPTS_DIR, PipelineError, load_config, log, run_main

EDITOR_PORTS = (6550,)  # MCP Toolkit editor plugin listens here while the editor is open


def editor_open() -> bool:
    for port in EDITOR_PORTS:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            pass
    return False


def import_done(glb: Path) -> bool:
    imp = glb.with_name(glb.name + ".import")
    if not imp.exists():
        return False
    text = imp.read_text(encoding="utf-8", errors="replace")
    if "valid=false" in text:
        return False
    m = re.search(r'^path="res://(\.godot/imported/[^"]+)"', text, re.M)
    return bool(m and (PROJECT_DIR / m.group(1)).exists())


def run_godot(godot: str, args: list[str], timeout: int) -> str:
    try:
        p = subprocess.run([godot, "--headless", "--path", str(PROJECT_DIR), *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError:
        raise PipelineError(f"Godot executable not found: {godot}",
                            "Fix the 'godot' path in .claude/skills/make-asset/config.json (use the _console.exe).")
    except subprocess.TimeoutExpired:
        raise PipelineError(f"Godot didn't finish within {timeout}s.",
                            "Close any Godot window stuck on a dialog and retry.")
    return (p.stdout or "") + (p.stderr or "")


def check(cfg: dict, glb: Path, expect_height: float | None = None, expect_tris: int | None = None,
          expect_collision: str | None = None) -> dict:
    glb = glb.resolve()
    rel = glb.relative_to(PROJECT_DIR).as_posix()
    res_path = "res://" + rel
    godot = cfg["godot"]
    errors = []
    extra = []
    if editor_open():
        # Never run a second import next to the open editor, and never wait for it: the editor imports
        # the file itself the next time its window is focused. Validate read-only via the glTF importer.
        log("Godot editor is open: checking the file read-only; the editor imports it when you next switch to it.")
        extra = ["--gltf"]
    else:
        log("Importing in headless Godot...")
        out = run_godot(godot, ["--import"], timeout=600)
        errors = [l for l in out.splitlines() if ("ERROR" in l or "error" in l.lower()) and rel.split("/")[-1].split(".")[0] in l]
        if not import_done(glb):
            raise PipelineError(f"Godot did not import {res_path}.",
                                "The GLB may be damaged. Godot's output:\n" + "\n".join(out.splitlines()[-25:]))
    out = run_godot(godot, ["--script", str(SCRIPTS_DIR / "godot_check.gd"), "--", res_path, *extra], timeout=180)
    m = re.search(r"CHECK_OK (\{.*\})", out)
    if not m:
        raise PipelineError(f"Godot imported {res_path} but couldn't load it as a scene.",
                            "Godot's output:\n" + "\n".join(out.splitlines()[-25:]))
    info = json.loads(m.group(1))
    load_errors = [l for l in out.splitlines() if l.startswith("ERROR") or "SCRIPT ERROR" in l]
    info["import_errors"] = errors + load_errors
    problems = []
    if info["meshes"] == 0 or info["triangles"] == 0:
        problems.append("the scene has no visible mesh")
    if abs(info["aabb_min"][1]) > 0.01:
        problems.append(f"bottom is at y={info['aabb_min'][1]:.3f} instead of 0 (won't sit on the floor)")
    if expect_height and abs(info["aabb_size"][1] - expect_height) > 0.02 * expect_height + 0.005:
        problems.append(f"height is {info['aabb_size'][1]:.3f} m, expected {expect_height} m")
    if expect_tris and info["triangles"] > expect_tris * 1.02:
        problems.append(f"{info['triangles']} triangles, over the budget of {expect_tris}")
    if expect_collision:
        want = {"trimesh": "ConcavePolygonShape3D", "convex": "ConvexPolygonShape3D", "none": None}[expect_collision]
        if read_mode(glb) != expect_collision:
            problems.append(f"the file isn't marked for '{expect_collision}' collision")
        # The read-only (--gltf) check skips Godot's import step, which is what builds the body, so
        # the shapes can only be counted after a real import.
        elif not extra and (info["collision_shapes"] != ([want] if want else [])):
            problems.append(f"expected {want or 'no'} collision but Godot built {info['collision_shapes'] or 'none'}")
    info["collision"] = expect_collision or read_mode(glb)
    info["problems"] = problems
    if problems:
        raise PipelineError("Godot loaded the prop but it's wrong: " + "; ".join(problems) + ".",
                            "This points at the Blender finishing step; re-run make_asset.py with --from-raw "
                            "to redo just that part, and report the problem if it persists.")
    log(f"Godot OK: {info['triangles']} triangles, size {['%.3f' % v for v in info['aabb_size']]} m (x,y,z)")
    return info


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glb", required=True)
    ap.add_argument("--height", type=float)
    ap.add_argument("--tris", type=int)
    ap.add_argument("--collision", choices=("trimesh", "convex", "none"))
    a = ap.parse_args()
    p = Path(a.glb)
    if not p.is_absolute():
        p = PROJECT_DIR / p
    print(json.dumps(check(load_config(), p, a.height, a.tris, a.collision), indent=1))


if __name__ == "__main__":
    run_main(main)
