"""Make one game prop end to end: text -> image -> 3D -> Blender finish -> Godot.

    python make_asset.py --id wooden_stool --prompt "a simple wooden stool" --height 0.45
        [--tris 4000] [--seed 123] [--image ref.png] [--from-raw] [--force]

Each run is one "attempt" (max 3 per asset, see config.json). It leaves the
result with status needs_review; a human or Claude then looks at preview.png
and sets approved / rejected with manifest.py.

  --image PATH   skip text-to-image and use this picture
  --stop-after-image
                 only make the reference image (8 s) so it can be checked before the
                 12-minute 3D step; continue with --resume, or re-run for a new image.
                 Image-only attempts don't count towards max_attempts.
  --resume       continue the latest attempt after a crash: skips finished stages and
                 re-attaches to a 3D job still running in ComfyUI (not a new attempt)
  --shape hard|soft
                 hard keeps edges crisp (default), soft is for organic things (remembered per asset)
  --normal-strength N
                 how strongly the baked surface bumps show, 0-1 (remembered per asset)
  --collision trimesh|convex|none
                 what characters bump into (remembered per asset): trimesh = the exact shape
                 (default), convex = one simple hull, none = walk straight through
  --from-raw     redo only Blender + Godot from the last attempt's raw model (no GPU time, does
                 not count as an attempt). Also the way to change --tris, --tex, --shape or
                 --normal-strength of a prop whose raw model is a full-detail master.
  --force        allow more than max_attempts (only when the user asked)
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import time
from pathlib import Path

import manifest as mf
from common import (Comfy, PipelineError, PipelineLock, PROJECT_DIR, SCRIPTS_DIR, load_config, log, project_path, run_main)
from gen_image import generate_image
from gen_model import generate_model
from godot_check import check as godot_check
from collision import HINTS as COLLISION_HINTS, set_collision


def stage(asset_id: str, step: str, detail: str = ""):
    """One short machine-readable progress line: watchers grep '^STAGE' instead of reading logs."""
    print(f"STAGE {asset_id} {step}{(' ' + detail) if detail else ''} @{time.strftime('%H:%M')}", flush=True)


def run_blender(cfg, raw: Path, final: Path, thumbs: Path, height, tris, tex, report: Path, logfile: Path,
                normal_strength: float = 1.0, shape: str = "soft", shape_mesh: Path | None = None):
    cmd = [cfg["blender"], "-b", "--factory-startup", "--python", str(SCRIPTS_DIR / "blender_finish.py"), "--",
           "--in", str(raw), "--out", str(final), "--thumbs", str(thumbs), "--height", str(height),
           "--tris", str(tris), "--tex", str(tex), "--report", str(report),
           "--normal-strength", str(normal_strength), "--shape", shape]
    if shape_mesh and shape_mesh.exists():
        cmd += ["--shape-mesh", str(shape_mesh)]
    log("Finishing in Blender (simplify, transfer textures, origin, scale, thumbnails)...")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    except FileNotFoundError:
        raise PipelineError(f"Blender not found at {cfg['blender']}.",
                            "Fix the 'blender' path in .claude/skills/make-asset/config.json.")
    except subprocess.TimeoutExpired:
        raise PipelineError("Blender took over 15 minutes and was stopped.",
                            "The raw model may be huge; retry with a new seed.")
    out = (p.stdout or "") + (p.stderr or "")
    logfile.write_text(out, encoding="utf-8")
    if "FINISH_OK" not in out:
        reason = next((l.split("FINISH_ERROR:", 1)[1].strip() for l in out.splitlines() if "FINISH_ERROR:" in l),
                      "Blender stopped without saying why")
        raise PipelineError(f"Blender step failed: {reason}", f"Full Blender log: {logfile}")
    return json.loads(report.read_text(encoding="utf-8"))


def warnings_for(rep: dict) -> list[str]:
    w = []
    parts = rep.get("parts", {})
    if parts.get("largest_share", 1) < 0.85:
        w.append(f"model is split into {parts.get('significant')} sizeable separate pieces "
                 f"(largest is only {parts.get('largest_share', 0):.0%}): check for floating or fused junk")
    if parts.get("tiny_fragments", 0) > 15:
        w.append(f"{parts['tiny_fragments']} tiny floating fragments")
    d = rep.get("dimensions_m", {})
    if d and d["height"] > 0 and max(d["width"], d["depth"]) / d["height"] > 6:
        w.append("very flat and wide: may be a background slab or a lying-down object")
    return w


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True, help="stable snake_case id, e.g. wooden_stool")
    ap.add_argument("--prompt", help="what the prop is, in plain words (required for new assets)")
    ap.add_argument("--height", type=float, help="target height in metres")
    ap.add_argument("--tris", type=int, help="triangle budget")
    ap.add_argument("--tex", type=int, help="final texture size in px")
    ap.add_argument("--shape", help="hard = crisp edges (furniture, machines, boxes); soft = organic (characters, plants)")
    ap.add_argument("--normal-strength", type=float,
                    help="surface bump strength 0-1 (default from config; use 0 for characters and smooth toys)")
    ap.add_argument("--collision", choices=sorted(COLLISION_HINTS),
                    help="trimesh = exact shape (default), convex = one simple hull, none = no collision")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--image", help="use this reference image instead of generating one")
    ap.add_argument("--from-raw", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--stop-after-image", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    cfg = load_config()
    d = cfg["defaults"]
    mf.check_id(a.id)
    m = mf.load()
    entry = mf.get(m, a.id) or {}
    prompt = a.prompt or entry.get("prompt")
    if not prompt:
        raise PipelineError(f"'{a.id}' is a new asset, so --prompt is required.")
    height = a.height or entry.get("height_m") or d["height_m"]
    tris = a.tris or entry.get("tri_budget") or d["tri_budget"]
    tex = a.tex or d["texture_size"]
    nstr = next(v for v in (a.normal_strength, entry.get("normal_strength"), d.get("normal_strength"), 1.0)
                if v is not None)
    shape = a.shape or entry.get("shape") or d["shape"]
    if shape not in (cfg.get("shape_profiles") or {}):
        raise PipelineError(f"Unknown --shape '{shape}'.", "Use hard or soft (see shape_profiles in config.json).")
    collision = a.collision or entry.get("collision") or d.get("collision", "trimesh")
    attempts = entry.get("attempts") or 0
    work = project_path(cfg["work_dir"]) / a.id
    props_dir = project_path(cfg["props_dir"]) / a.id
    final_glb = props_dir / f"{a.id}.glb"

    if a.resume:
        if attempts == 0 or not (work / f"attempt-{attempts}").exists():
            raise PipelineError(f"'{a.id}' has no attempt to resume.", "Run without --resume.")
        att_dir = work / f"attempt-{attempts}"
        seed = entry.get("seed")
    elif a.from_raw:
        if attempts == 0:
            raise PipelineError(f"'{a.id}' has no previous attempt to reuse.", "Run without --from-raw.")
        att_dir = work / f"attempt-{attempts}"
        seed = entry.get("seed")
        if not (att_dir / "raw.glb").exists():
            raise PipelineError(f"No raw model in {att_dir}.", "Run without --from-raw.")
    else:
        last = work / f"attempt-{attempts}"
        # The latest attempt never reached 3D (image-only or crashed): it isn't a full attempt, reuse its number.
        reuse = attempts > 0 and last.exists() and not (last / "raw.glb").exists()
        full = attempts - 1 if reuse else attempts
        if full >= cfg["max_attempts"] and not a.force:
            mf.upsert(a.id, status="flagged",
                      note=f"stopped after {full} attempts; needs a human decision")
            raise PipelineError(f"'{a.id}' has already been tried {full} times (the limit).",
                                "Flagged for the user. Show them the previews in "
                                f"{work} and ask how to proceed; only retry with --force if they say so.")
        if not reuse:
            attempts += 1
        seed = a.seed if a.seed is not None else random.randint(1, 2**31 - 1)
        att_dir = work / f"attempt-{attempts}"
        if att_dir.exists():
            shutil.rmtree(att_dir)
        att_dir.mkdir(parents=True)
    rel_path = "res://" + final_glb.relative_to(PROJECT_DIR).as_posix()
    mf.upsert(a.id, prompt=prompt, height_m=height, tri_budget=tris, seed=seed, status="generating",
              attempts=attempts, path=rel_path, note="", normal_strength=nstr, shape=shape, collision=collision)
    t0 = time.time()
    lock = None
    try:
        if not a.from_raw:
            lock = PipelineLock(project_path(cfg["work_dir"]) / ".pipeline.lock", a.id,
                                on_wait=lambda h: stage(a.id, "queued", f"behind {h.get('id')} (since {h.get('since')})"))
            lock.__enter__()
            comfy = Comfy(cfg["comfy_url"])
            comfy.ping()
            image = att_dir / "image.png"
            stage(a.id, "1/4 image", f"attempt {attempts}")
            if a.resume and image.exists():
                full_prompt = None
            elif a.image:
                shutil.copyfile(a.image, image)
                full_prompt = "(image supplied by user)"
            else:
                full_prompt = generate_image(cfg, comfy, prompt, seed, image)
            if full_prompt is not None:
                (att_dir / "attempt.json").write_text(json.dumps(
                    {"id": a.id, "prompt": prompt, "full_prompt": full_prompt, "seed": seed, "height_m": height,
                     "tri_budget": tris}, indent=1), encoding="utf-8")
            if a.stop_after_image:
                mf.upsert(a.id, status="needs_review", note="image only; check image.png, then --resume")
                stage(a.id, "image-ready")
                print(f"\nIMAGE_READY {image}\nCheck it, then continue with: make_asset.py --id {a.id} --resume")
                return 0
            if not (a.resume and (att_dir / "raw.glb").exists()):
                stage(a.id, "2/4 3d-model", "about 10-20 min")
                # ComfyUI delivers a full-detail master; Blender makes the game model from it.
                generate_model(cfg, comfy, image, seed, d.get("master_tris") or tris, d["bake_texture_size"],
                               att_dir / "raw.glb", game_tris=tris, shape_out=att_dir / "shape.glb",
                               job_file=att_dir / "comfy_job.json", shape=shape)
        thumbs = att_dir / "thumbs"
        stage(a.id, "3/4 blender")
        rep = run_blender(cfg, att_dir / "raw.glb", att_dir / "final.glb", thumbs, height, tris, tex,
                          att_dir / "report.json", att_dir / "blender.log", nstr, shape,
                          # hard props: ComfyUI's crease-keeping game mesh (soft ones are simplified in Blender)
                          att_dir / "shape.glb" if (cfg["shape_profiles"][shape].get("game_mesh")) else None)
        props_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(att_dir / "final.glb", final_glb)
        set_collision(final_glb, collision, a.id)  # name hint: Godot builds the collision body on import
        stage(a.id, "4/4 godot")
        info = godot_check(cfg, final_glb, height, tris, collision)
    except PipelineError as e:
        # Technical failures don't use up one of the max_attempts (those are for judging the look).
        counted = attempts if (a.from_raw or a.resume) else attempts - 1
        mf.upsert(a.id, status="failed", attempts=counted, note=e.what[:300])
        stage(a.id, "failed", " ".join(e.what[:120].split()))
        raise
    finally:
        if lock:  # free the pipeline for a queued prop right away, also after an image-only stop
            lock.__exit__()
    warns = warnings_for(rep)
    stage(a.id, "done", f"{info['triangles']} tris, {len(warns)} warnings, {round((time.time() - t0) / 60, 1)} min")
    mf.upsert(a.id, status="needs_review", triangles=info["triangles"], note="; ".join(warns))
    summary = {"id": a.id, "attempt": attempts, "seed": seed, "status": "needs_review", "glb": rel_path,
               "preview": str(thumbs / "preview.png"), "image": str(att_dir / "image.png"),
               "triangles": info["triangles"], "collision": collision, "size_m": rep["dimensions_m"], "parts": rep["parts"],
               "textures": [t["to"] for t in rep["textures"]], "glb_mb": round(rep["glb_bytes"] / 1e6, 2),
               "warnings": warns, "minutes": round((time.time() - t0) / 60, 1)}
    (att_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print("\nRESULT " + json.dumps(summary, indent=1))
    print(f"\nNext: look at {summary['preview']} and {summary['image']}, then run\n"
          f"  python manifest.py set-status --id {a.id} --status approved   (or rejected + retry)")
    return 0


if __name__ == "__main__":
    run_main(main)
