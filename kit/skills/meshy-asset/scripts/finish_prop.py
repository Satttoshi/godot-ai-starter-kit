"""Put a downloaded Meshy prop into the game: res://assets/props/<id>/<id>.glb.

    python finish_prop.py --id oil_barrel --model <FETCHED model.glb> --height 0.9 [--tris 4000]
        [--collision trimesh|convex|none] [--thumb <FETCHED thumb.png>]
        [--image-task T] [--model-task T] [--resize-task T] [--prompt "..."]

The model is Meshy's own: made at the triangle budget (target_polycount) and sized with resize_model (real height,
origin at the bottom). This script doesn't change its mesh or textures. It
  * measures it and checks height, origin and triangle count,
  * corrects a small size or origin miss itself, by putting the model under a scaled and moved root node (free;
    says so in the warnings). A model far off, or over the budget, fails with what to do in Meshy instead,
  * names the mesh with Godot's collision hint (-col exact shape, -convcol one hull), so Godot builds a
    StaticBody3D with a CollisionShape3D on import,
  * checks it in Godot and writes the manifest entry (status needs_review).
Re-run it on the same download to change collision: no credits. Ends with  RESULT {json}.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import glb
import manifest as mf
from common import PipelineError, check_id, load_config, log, project_path, run_main, work_dir
from godot_check import check_prop

HINTS = {"trimesh": "-col", "convex": "-convcol", "none": ""}
FIX_LIMIT = 0.25   # correct a size miss up to 25 % here; beyond that something went wrong in Meshy


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True)
    ap.add_argument("--model", required=True, help="the GLB fetch.py saved (of the resize task)")
    ap.add_argument("--height", type=float, help="metres; default: the manifest's, else config default")
    ap.add_argument("--tris", type=int, help="triangle budget; default: the manifest's, else config 'prop'")
    ap.add_argument("--collision", choices=sorted(HINTS))
    ap.add_argument("--thumb", help="Meshy's thumbnail (fetched), kept next to the work files for review")
    ap.add_argument("--image-task"); ap.add_argument("--model-task"); ap.add_argument("--resize-task")
    ap.add_argument("--prompt")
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

    gltf, rest = glb.read(src)
    m = glb.measure(gltf)
    h = m["size"][1]
    warnings = []
    if h <= 1e-6:
        raise PipelineError("The model is completely flat (zero height).", "Regenerate it.")
    if m["triangles"] > tris * 1.05:
        raise PipelineError(f"The model has {m['triangles']} triangles, over the budget of {tris}.",
                            f"Bring it down in Meshy: remesh_model with target_polycount {tris} (5 credits), then "
                            "resize_model again, download and re-run this. Next time pass the budget as target_polycount.")
    miss = abs(h - height) / height
    off_centre = max(abs(m["min"][0] + m["max"][0]), abs(m["min"][2] + m["max"][2])) / 2
    if miss > FIX_LIMIT:
        raise PipelineError(f"The model is {h:.3f} m tall, expected {height} m.",
                            f"Resize it in Meshy: resize_model with resize_height {height} and origin_at bottom (1 credit), "
                            "download that task's model and re-run this.")
    if miss > 0.02 or abs(m["min"][1]) > 0.005 * height or off_centre > 0.02 * max(m["size"]):
        s = height / h
        cx, cz = (m["min"][0] + m["max"][0]) / 2, (m["min"][2] + m["max"][2]) / 2
        glb.wrap_root(gltf, s, (-cx * s, -m["min"][1] * s, -cz * s))
        warnings.append(f"size/origin corrected here (was {h:.3f} m tall, bottom at {m['min'][1]:.3f}); "
                        "resize_model with origin_at bottom avoids this")
        m = glb.measure(gltf)

    names = []
    for n, i in enumerate(m["mesh_nodes"]):
        base = a.id if len(m["mesh_nodes"]) == 1 else f"{a.id}_{n}"
        gltf["nodes"][i]["name"] = base + HINTS[collision]
        names.append(gltf["nodes"][i]["name"])

    dest = project_path(cfg["props_dir"]) / a.id / f"{a.id}.glb"
    glb.write(dest, gltf, rest)
    log(f"{a.id}: {m['triangles']} triangles, {m['size'][0]:.3f} x {m['size'][1]:.3f} x {m['size'][2]:.3f} m, "
        f"collision {collision}")
    wd = work_dir(cfg, a.id)
    thumb = None
    if a.thumb and Path(a.thumb).exists():
        thumb = wd / "thumb.png"
        if Path(a.thumb).resolve() != thumb.resolve():
            shutil.copyfile(a.thumb, thumb)
    info = check_prop(cfg, dest, height, tris, collision)

    res_path = "res://" + dest.relative_to(project_path(".")).as_posix()
    mf.upsert(a.id, kind="prop", prompt=a.prompt, status="needs_review", path=res_path, height_m=height,
              triangles=info["triangles"], collision=collision,
              meshy={"image_task": a.image_task, "model_task": a.model_task, "resize_task": a.resize_task,
                     "tri_budget": tris})
    if len(m["mesh_nodes"]) > 1:
        warnings.append(f"{len(m['mesh_nodes'])} separate meshes ({', '.join(names)}); fine if they are real parts")
    print("RESULT " + json.dumps({
        "id": a.id, "path": res_path, "thumb": str(thumb) if thumb else None, "height_m": height,
        "size_m": {"width": round(m["size"][0], 4), "height": round(m["size"][1], 4), "depth": round(m["size"][2], 4)},
        "triangles": info["triangles"], "collision": collision, "warnings": warnings,
        "checked_read_only": info["read_only"]}))


if __name__ == "__main__":
    run_main(main)
