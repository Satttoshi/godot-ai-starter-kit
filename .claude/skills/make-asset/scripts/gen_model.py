"""Stage 2: reference image -> textured 3D model (TRELLIS.2 via ComfyUI).

    python gen_model.py --image stool.png --seed 123 --tris 4000 --out stool_raw.glb

ComfyUI reduces the mesh to about --tris triangles and bakes textures at --bake-texture
pixels. The pipeline asks for a full-detail master (defaults.master_tris in config.json):
ComfyUI's bake onto a small mesh leaves flecks, so Blender makes the game model instead.
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from common import Comfy, PipelineError, apply_patch, load_config, log, outputs_of, run_main
from gen_image import check_nodes, load_workflow


GAME_MESH_SAVE = "9002"  # extra SaveGLB node added for profiles with a "game_mesh" section


def apply_shape_profile(cfg: dict, wf: dict, shape: str, decimate_id: str, game_tris: int) -> bool:
    """Apply a shape profile (see shape_profiles in config.json). Top-level entries override mesh-node
    settings by node type: the template's own settings smooth heavily, which melts hard-surface edges.

    A "game_mesh" section adds a second branch that simplifies the same mesh straight to the game's
    triangle budget with those settings and saves it without textures. ComfyUI's simplifier keeps
    creases far better than Blender's, so Blender uses that mesh as the game model and only transfers
    the textures onto it from the full-detail master. Returns True when the branch was added."""
    profiles = cfg.get("shape_profiles") or {}
    if shape not in profiles:
        raise PipelineError(f"Unknown shape '{shape}'.", f"Use one of: {', '.join(profiles) or '(none configured)'}.")
    prof = profiles[shape]
    for node in wf.values():
        node["inputs"].update(prof.get(node.get("class_type"), {}))
    game = prof.get("game_mesh")
    if not game:
        return False
    dec = wf[decimate_id]
    smooth = next((n for n in wf.values() if n.get("class_type") == "MeshSmoothNormals"), None)
    save = next((n for n in wf.values() if n.get("class_type") == "SaveGLB"), None)
    if not smooth or not save:
        raise PipelineError("Workflow has no MeshSmoothNormals or SaveGLB node to copy for the game mesh.",
                            "Regenerate the workflows with build_workflows.py.")
    wf["9186"] = {"class_type": "DecimateMesh",
                  "inputs": {**dec["inputs"], **game.get("DecimateMesh", {}), "target_face_count": int(game_tris)}}
    wf["9238"] = {"class_type": "MeshSmoothNormals",
                  "inputs": {**smooth["inputs"], **game.get("MeshSmoothNormals", {}), "mesh": ["9186", 0]}}
    wf[GAME_MESH_SAVE] = {"class_type": "SaveGLB",
                          "inputs": {**save["inputs"], "mesh": ["9238", 0], "filename_prefix": "make-asset/shape"}}
    return True


def glb_of(entry: dict, node_id: str):
    files = outputs_of(entry, node_id)
    return next((v[0] for v in files.values() if isinstance(v, list) and v and isinstance(v[0], dict)
                 and str(v[0].get("filename", "")).lower().endswith(".glb")), None)


def generate_model(cfg: dict, comfy: Comfy, image: Path, seed: int, tris: int, bake: int, out: Path,
                   job_file: Path | None = None, shape: str | None = None, game_tris: int | None = None,
                   shape_out: Path | None = None):
    """tris = triangle count of the textured model saved to `out` (the pipeline asks for a full-detail
    master). With a profile that has a "game_mesh" section, the untextured game mesh (game_tris
    triangles) is also saved, to `shape_out`."""
    if not image.exists():
        raise PipelineError(f"Input image not found: {image}")
    wf, meta = load_workflow("img2model")
    check_nodes(comfy, meta)
    p = meta["patch"]
    pid = None
    if job_file and job_file.exists():  # a previous run crashed while ComfyUI kept working
        old = json.loads(job_file.read_text(encoding="utf-8")).get("prompt_id")
        if old and comfy.job_state(old) != "unknown":
            pid = old
            log(f"Re-attaching to the 3D job already in ComfyUI ({pid[:8]}) instead of starting a new one.")
    if pid is None:
        comfy.wait_until_idle()
        comfy.free_vram()  # unload the image model first: 16 GB is tight for TRELLIS.2
        apply_patch(wf, p["image"], comfy.upload_image(image))
        apply_patch(wf, p["decimate"], int(tris))
        apply_shape_profile(cfg, wf, shape or cfg["defaults"]["shape"], p["decimate"][0],
                            game_tris or cfg["defaults"]["tri_budget"])
        apply_patch(wf, p["texture_size"], int(bake))
        for i, s in enumerate(p["seeds"]):
            apply_patch(wf, s, seed + i)
        log(f"Generating 3D model with TRELLIS.2 (seed {seed}); this usually takes 10-15 minutes...")
        pid = comfy.submit(wf)
        if job_file:
            job_file.write_text(json.dumps({"prompt_id": pid}), encoding="utf-8")
    entry = comfy.wait(pid, cfg["timeouts_s"]["model"], "3D generation")
    item = glb_of(entry, meta["output"])
    if not item:
        raise PipelineError("ComfyUI finished but returned no .glb file.",
                            "Retry once; if it repeats, open the workflow in ComfyUI and check the SaveGLB node.")
    comfy.download(item, out)
    if shape_out:
        game = glb_of(entry, GAME_MESH_SAVE)
        if game:
            comfy.download(game, shape_out)
            log(f"Game mesh saved: {shape_out}")
        elif shape_out.exists():
            shape_out.unlink()
    comfy.free_vram()
    log(f"Raw model saved: {out} ({out.stat().st_size / 1e6:.1f} MB)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--tris", type=int, default=None, help="triangle count of the textured model")
    ap.add_argument("--game-tris", type=int, default=None, help="triangle count of the game mesh (hard shapes)")
    ap.add_argument("--shape-out", help="where to save the untextured game mesh (hard shapes)")
    ap.add_argument("--bake-texture", type=int, default=None, help="texture bake resolution in ComfyUI")
    ap.add_argument("--shape", help="mesh profile from config.json: hard (crisp edges) or soft (organic)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = load_config()
    d = cfg["defaults"]
    seed = a.seed if a.seed is not None else random.randint(1, 2**31 - 1)
    generate_model(cfg, Comfy(cfg["comfy_url"]), Path(a.image), seed, a.tris or d.get("master_tris") or d["tri_budget"],
                   a.bake_texture or d["bake_texture_size"], Path(a.out), shape=a.shape, game_tris=a.game_tris,
                   shape_out=Path(a.shape_out) if a.shape_out else None)


if __name__ == "__main__":
    run_main(main)
