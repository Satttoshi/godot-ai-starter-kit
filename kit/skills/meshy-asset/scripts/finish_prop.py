"""Turn a downloaded Meshy prop into a game-ready GLB in res://assets/props/<id>/.

    python finish_prop.py --id oil_barrel --model <FETCHED path> --height 0.9 [--tris 4000]
        [--collision trimesh|convex|none] [--image-task T] [--model-task T] [--prompt "..."]

Blender: join, trim to budget, origin at bottom centre, scale to height, shrink textures, collision hint,
export, 2x2 preview. Then Godot loads and measures it, and the manifest gets the entry (status needs_review).
Re-run it on the same download to change height, budget or collision: no credits, no new download.
Ends with  RESULT {json}  on success.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

import manifest as mf
from common import gamekit, PipelineError, check_id, load_config, log, project_path, run_main, work_dir, SCRIPTS_DIR
from godot_check import check_prop


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True)
    ap.add_argument("--model", required=True, help="the GLB fetch.py saved")
    ap.add_argument("--height", type=float, help="metres; default: the manifest's, else config default")
    ap.add_argument("--tris", type=int, help="triangle budget; default: the manifest's, else config 'prop'")
    ap.add_argument("--collision", choices=("trimesh", "convex", "none"))
    ap.add_argument("--image-task"); ap.add_argument("--model-task"); ap.add_argument("--prompt")
    a = ap.parse_args()
    check_id(a.id)
    cfg = load_config()
    d = cfg["defaults"]
    old = mf.get(mf.load(), a.id) or {}
    height = a.height or old.get("height_m") or d["prop_height_m"]
    tris = a.tris or (old.get("meshy") or {}).get("tri_budget") or d["tri_budget"]["prop"]
    collision = a.collision or old.get("collision") or d["collision"]
    src = Path(a.model)
    if not src.exists():
        raise PipelineError(f"Downloaded model not found: {src}", "Run fetch.py first and pass the FETCHED path.")

    wd = work_dir(cfg, a.id)
    out = wd / "final.glb"
    report = wd / "report.json"
    cmd = [cfg["blender"], "-b", "--factory-startup", "--python", str(SCRIPTS_DIR / "blender_prop.py"), "--",
           "--in", str(src), "--out", str(out), "--name", a.id, "--height", str(height), "--tris", str(tris),
           "--tex", str(d["texture_size"]), "--collision", collision, "--thumbs", str(wd / "thumbs"),
           "--report", str(report)]
    log(f"Blender: finishing {a.id} ({height} m, max {tris} triangles, collision {collision}) ...")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    except FileNotFoundError:
        raise PipelineError(f"Blender not found: {cfg['blender']}",
                            f"Set \"blender\" in {gamekit.MACHINE_FILE} (macOS: /Applications/Blender.app/Contents/MacOS/Blender).")
    text = (p.stdout or "") + (p.stderr or "")
    (wd / "blender.log").write_text(text, encoding="utf-8")
    if "FINISH_OK" not in text:
        err = next((l for l in text.splitlines() if l.startswith("FINISH_ERROR")), "Blender failed (see blender.log)")
        raise PipelineError(err.replace("FINISH_ERROR: ", "Blender: "), f"Details in {wd / 'blender.log'}.")
    rep = json.loads(report.read_text(encoding="utf-8"))

    dest_dir = project_path(cfg["props_dir"]) / a.id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{a.id}.glb"
    shutil.copyfile(out, dest)
    info = check_prop(cfg, dest, height, tris, collision)

    res_path = "res://" + dest.relative_to(project_path(".")).as_posix()
    mf.upsert(a.id, kind="prop", prompt=a.prompt, status="needs_review", path=res_path, height_m=height,
              triangles=info["triangles"], collision=collision,
              meshy={"image_task": a.image_task, "model_task": a.model_task, "tri_budget": tris})
    warnings = []
    if rep["parts"]["largest_share"] < 0.85:
        warnings.append(f"{rep['parts']['count']} separate parts, largest only {rep['parts']['largest_share']:.0%}: floating junk?")
    if rep["trimmed"]:
        warnings.append(f"Meshy gave {rep['tris_from_meshy']} triangles; trimmed to {rep['tris']} (set target_polycount lower next time)")
    print("RESULT " + json.dumps({"id": a.id, "path": res_path, "preview": rep["preview"], "height_m": height,
                                  "size_m": rep["dimensions_m"], "triangles": info["triangles"],
                                  "collision": collision, "warnings": warnings,
                                  "checked_read_only": info["read_only"]}))


if __name__ == "__main__":
    run_main(main)
