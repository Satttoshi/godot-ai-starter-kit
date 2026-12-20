"""Stage 1: text -> reference image (Z-Image Turbo via ComfyUI).

    python gen_image.py --subject "a simple wooden stool" --seed 123 --out stool.png

The subject is wrapped in the shared style from style.txt so all props match.
"""
from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

from common import (Comfy, PipelineError, WORKFLOWS_DIR, apply_patch, load_config, log, outputs_of,
                    project_path, run_main)


def compose_prompt(cfg: dict, subject: str) -> str:
    style_path = project_path(cfg["style_file"])
    if not style_path.exists():
        raise PipelineError(f"Style file missing: {style_path}", "Restore style.txt in the skill folder.")
    lines = [l.strip() for l in style_path.read_text(encoding="utf-8").splitlines()
             if l.strip() and not l.strip().startswith("#")]
    style = " ".join(lines)
    if "{subject}" not in style:
        return f"{subject}. {style}"
    # The style already says "A single {subject}", so drop a leading article from the subject.
    subj = re.sub(r"^(a|an|the|one)\s+", "", subject.strip().rstrip("."), flags=re.I)
    return style.replace("{subject}", subj)


def load_workflow(name: str):
    api_p, meta_p = WORKFLOWS_DIR / f"{name}.api.json", WORKFLOWS_DIR / f"{name}.meta.json"
    if not api_p.exists() or not meta_p.exists():
        raise PipelineError(f"Workflow '{name}' hasn't been built yet.",
                            "Run: python .claude/skills/make-asset/scripts/build_workflows.py")
    return json.loads(api_p.read_text(encoding="utf-8")), json.loads(meta_p.read_text(encoding="utf-8"))


def check_nodes(comfy: Comfy, meta: dict):
    oi = comfy.object_info()
    missing = [t for t in meta["node_types"] if t not in oi]
    if missing:
        raise PipelineError(f"ComfyUI no longer has these node types: {', '.join(missing)}.",
                            "ComfyUI was probably updated. Run build_workflows.py to rebuild the workflows.")


def generate_image(cfg: dict, comfy: Comfy, subject: str, seed: int, out: Path, size: int | None = None) -> str:
    wf, meta = load_workflow("t2i")
    check_nodes(comfy, meta)
    size = size or cfg["defaults"]["image_size"]
    prompt_text = compose_prompt(cfg, subject)
    p = meta["patch"]
    apply_patch(wf, p["prompt"], prompt_text)
    apply_patch(wf, p["width"], size)
    apply_patch(wf, p["height"], size)
    for s in p["seeds"]:
        apply_patch(wf, s, seed)
    comfy.wait_until_idle()
    comfy.free_vram()  # never share the GPU with a leftover 3D model
    log(f"Generating image (seed {seed})...")
    pid = comfy.submit(wf)
    entry = comfy.wait(pid, cfg["timeouts_s"]["image"], "Image generation")
    imgs = outputs_of(entry, meta["output"]).get("images") or []
    if not imgs:
        raise PipelineError("ComfyUI finished but returned no image.", "Retry once; if it repeats, check the ComfyUI console.")
    comfy.download(imgs[0], out)
    log(f"Image saved: {out}")
    return prompt_text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--subject", required=True, help="what the prop is, in plain words")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--size", type=int, default=None, help="image width/height in px (default from config)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = load_config()
    seed = a.seed if a.seed is not None else random.randint(1, 2**31 - 1)
    generate_image(cfg, Comfy(cfg["comfy_url"]), a.subject, seed, Path(a.out), a.size)


if __name__ == "__main__":
    run_main(main)
