"""make-texture: plain words -> a tileable surface texture (colour + normal map) for Godot.

    python make_texture.py --id grass --prompt "a grass lawn seen from directly above: ..." --tile-m 3
    python make_texture.py --id grass --prompt "..." --stop-after-image     # only the source image (6-10 s)
    python make_texture.py --id grass --from seamless                       # keep the image, redo the rest
    python make_texture.py --id grass --from finish --saturation-match 0.5  # no GPU, instant

Stages: image (Z-Image) -> seamless (shift + repaint) -> maps (Marigold normals + shadow-free colour)
-> finish (colour fix, resize, preview, scores) -> files in assets/textures/<id>/ and a manifest entry.
Needs numpy + Pillow, so it restarts itself under ComfyUI's Python ("comfy_python" in ~/.claude/godot-kit/machine.json).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL.parent.parent / "lib"))  # <kit>/lib: finds the game and its settings
import gamekit  # noqa: E402

CFG = gamekit.load_config("make-texture")

try:
    import numpy as np
    from PIL import Image, ImageFilter
except ImportError:  # system Python has no numpy: run again under ComfyUI's Python
    if os.environ.get("MAKE_TEXTURE_REEXEC"):
        raise
    py = CFG.get("comfy_python") or ""
    if not py or not Path(py).exists():
        print(f"FAILED: ComfyUI's Python not found at '{py}'\nTRY:    Set \"comfy_python\" in {gamekit.MACHINE_FILE} "
              "to the python of your ComfyUI install (it has numpy and Pillow).")
        sys.exit(2)
    sys.exit(subprocess.call([py, *sys.argv], env={**os.environ, "MAKE_TEXTURE_REEXEC": "1"}))

sys.path.insert(0, str(SKILL / "scripts" / "comfy"))  # the ComfyUI client
from common import (Comfy, PipelineError, PipelineLock, apply_patch, find_template, load_config, load_workflow,  # noqa: E402
                    log, outputs_of, project_path, run_main)
from ui_to_api import convert, find_one, prune  # noqa: E402

STAGES = ["image", "seamless", "maps", "finish"]


def stage(tid, step, detail=""):
    print(f"STAGE {tid} {step}" + (f"  {detail}" if detail else ""), flush=True)


# ------------------------------------------------------------------ image helpers

def arr(img):
    return np.asarray(img.convert("RGB")).astype(np.float32) / 255.0


def to_img(a):
    return Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))


def roll(img, dx, dy):
    return Image.fromarray(np.roll(np.asarray(img), (dy, dx), axis=(0, 1)))


def wrap_blur(a, sigma):
    """Gaussian blur that treats the image as endlessly repeating, so the result still tiles."""
    pad = int(min(a.shape[0] // 2, sigma * 3))
    p = np.pad(a, ((pad, pad), (pad, pad), (0, 0)), mode="wrap")
    out = arr(to_img(p).filter(ImageFilter.GaussianBlur(sigma)))  # 8-bit is enough for a blur this wide
    return out[pad:-pad, pad:-pad]


def wrap_resize(a, size):
    """Resize without disturbing the edges: pad with wrapped content, resize, crop. Values must be 0..1."""
    n = a.shape[0]
    if n == size:
        return a
    pad = 16
    p = np.pad(a, ((pad, pad), (pad, pad), (0, 0)), mode="wrap")
    s = size / n
    big = to_img(p).resize((round(p.shape[1] * s), round(p.shape[0] * s)), Image.LANCZOS)
    o = round(pad * s)
    return arr(big.crop((o, o, o + size, o + size)))


def seam_score(a):
    """Step across the wrap divided by the usual step between neighbouring pixels. About 1 = no seam."""
    g = a.mean(axis=2)
    inner = (np.abs(g[1:] - g[:-1]).mean() + np.abs(g[:, 1:] - g[:, :-1]).mean()) / 2 + 1e-6
    return round(float(max(np.abs(g[:, 0] - g[:, -1]).mean(), np.abs(g[0] - g[-1]).mean()) / inner), 2)


def repeat_score(a):
    """How strongly the image repeats itself inside one tile (0 = not at all, 1 = exact copy)."""
    g = np.asarray(to_img(a).convert("L").resize((256, 256))).astype(np.float32)
    g = (g - g.mean()) / (g.std() + 1e-6)
    f = np.fft.fft2(g)
    ac = np.fft.ifft2(f * np.conj(f)).real / g.size
    return round(float(max(ac[0, 16:129].max(), ac[16:129, 0].max())), 2)


# ------------------------------------------------------------------ stage: image

def compose_prompt(subject):
    lines = [l.strip() for l in gamekit.skill_file("make-texture", "style.txt").read_text(encoding="utf-8").splitlines()
             if l.strip() and not l.strip().startswith("#")]
    return " ".join(lines).replace("{subject}", subject.strip().rstrip("."))


def t2i_workflow(prompt, seed, size=None):
    wf, meta = load_workflow("t2i")
    wf = copy.deepcopy(wf)
    p = meta["patch"]
    apply_patch(wf, p["prompt"], prompt)
    if size:
        apply_patch(wf, p["width"], size)
        apply_patch(wf, p["height"], size)
    for s in p["seeds"]:
        apply_patch(wf, s, seed)
    return wf, meta


def gen_image(c, prompt, seed, out):
    wf, meta = t2i_workflow(prompt, seed, CFG["generate_size"])
    c.wait_until_idle()
    c.free_vram()
    e = c.wait(c.submit(wf), 300, "Image generation")
    c.download(outputs_of(e, meta["output"])["images"][0], out)


# ------------------------------------------------------------------ stage: seamless

def cross_mask(n, rng):
    """A cross through the centre. Its arms change width along their length (no straight edge to spot) and
    fade out just before the border, so the border pixels stay untouched and keep matching across the wrap."""
    base = n // 10
    pts = np.arange(0, n + 64, 64)
    m = np.zeros((n, n), np.float32)
    yy, xx = np.mgrid[0:n, 0:n]
    for vertical in (True, False):
        lo = np.interp(np.arange(n), pts, base * rng.uniform(0.6, 1.4, len(pts)))
        hi = np.interp(np.arange(n), pts, base * rng.uniform(0.6, 1.4, len(pts)))
        if vertical:
            m = np.maximum(m, (xx >= n // 2 - lo[:, None]) & (xx <= n // 2 + hi[:, None]))
        else:
            m = np.maximum(m, (yy >= n // 2 - lo[None, :]) & (yy <= n // 2 + hi[None, :]))
    edge = np.minimum(np.minimum(xx, n - 1 - xx), np.minimum(yy, n - 1 - yy))
    m[edge < CFG["seam_margin"]] = 0
    return Image.fromarray((m * 255).astype(np.uint8))


def spots_mask(n, centres, r):
    yy, xx = np.mgrid[0:n, 0:n]
    m = np.zeros((n, n), np.uint8)
    for cx, cy in centres:
        m[(xx - cx) ** 2 + (yy - cy) ** 2 <= r * r] = 255
    return Image.fromarray(m)


def repaint(c, img, mask, prompt, seed, denoise, tmp_dir):
    """Let Z-Image repaint the white part of the mask. Pixels outside it are kept exactly."""
    wf, meta = t2i_workflow(prompt, seed)
    p = meta["patch"]
    sampler = p["seeds"][0][0]
    vae_loader = next(k for k, v in wf.items() if v["class_type"] == "VAELoader")
    softmask = mask.filter(ImageFilter.GaussianBlur(12))
    rgba = img.convert("RGB").copy()
    rgba.putalpha(Image.eval(softmask, lambda v: 255 - v))  # transparent = repaint
    tmp = tmp_dir / "_repaint_in.png"
    rgba.save(tmp)
    wf["tx_load"] = {"class_type": "LoadImage", "inputs": {"image": c.upload_image(tmp)}}
    wf["tx_enc"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["tx_load", 0], "vae": [vae_loader, 0]}}
    wf["tx_mask"] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["tx_enc", 0], "mask": ["tx_load", 1]}}
    wf[sampler]["inputs"]["latent_image"] = ["tx_mask", 0]
    wf[sampler]["inputs"]["denoise"] = denoise
    wf.pop(p["width"][0], None)
    c.wait_until_idle()
    e = c.wait(c.submit(wf), 300, "Seam repaint")
    out = tmp_dir / "_repaint_out.png"
    c.download(outputs_of(e, meta["output"])["images"][0], out)
    new = Image.open(out).convert("RGB")
    result = Image.composite(new, img.convert("RGB"), softmask)
    tmp.unlink()
    out.unlink()
    return result


def make_seamless(c, src, prompt, seed, denoise, work):
    n = src.size[0]
    h, q = n // 2, n // 4
    rng = np.random.default_rng(seed)
    # 1. the seams of the shifted image form a cross in the middle: repaint it, except its last bit at the border
    a = repaint(c, roll(src, h, h), cross_mask(n, rng), prompt, seed + 1, denoise, work)
    # 2. shift those four leftover bits of seam (two after wrapping) inside and repaint them as small spots.
    #    Small areas come out with a different grain when repainted freely, so this pass is gentler.
    r = CFG["seam_margin"] + 40
    return repaint(c, roll(a, q, q), spots_mask(n, [(h + q, q), (q, h + q)], r), prompt, seed + 2, denoise * 0.8, work)


# ------------------------------------------------------------------ stage: maps

def marigold(c, comfy_cfg, kind, src, dest):
    ui = json.loads(find_template(comfy_cfg, CFG["marigold_templates"][kind]).read_text(encoding="utf-8"))
    api = convert(ui, c.object_info())
    save = find_one(api, "SaveImageAdvanced", "image output")
    api = prune(api, [save])
    api[save]["inputs"]["filename_prefix"] = f"make-texture/{kind}"
    api[find_one(api, "MarigoldV2PostProcess", "post-process")]["inputs"]["prediction"] = kind
    api[find_one(api, "LoadImage", "input image")]["inputs"]["image"] = c.upload_image(src)
    c.wait_until_idle()
    e = c.wait(c.submit(api), 1500, f"Marigold {kind}")
    c.download(outputs_of(e, save)["images"][0], dest)


def make_maps(c, comfy_cfg, tile, work):
    """Marigold doesn't know the image repeats, so its answer near the left edge doesn't match the right edge.
    Fix: estimate four times, each on the tile shifted by half in x and/or y, and blend so that every estimate
    counts fully at its own centre and not at all at its own border."""
    n = tile.size[0]
    h = n // 2
    w1 = np.sin(np.pi * (np.arange(n) + 0.5) / n) ** 2      # 0 at the border, 1 in the middle
    for kind, name in (("normals", "normal_raw"), ("albedo", "albedo_raw")):
        # The two kinds are two variants of one 20 GB model. Unload before each, or both sit in video
        # memory at once, it overflows, and a 10 s step takes 10 minutes.
        c.free_vram()
        total = np.zeros((n, n, 3), np.float32)
        for dx, dy in ((0, 0), (h, 0), (0, h), (h, h)):
            src, tmp = work / "_shifted.png", work / "_estimate.png"
            roll(tile.convert("RGB"), dx, dy).save(src)
            marigold(c, comfy_cfg, kind, src, tmp)
            est = arr(Image.open(tmp).convert("RGB").resize((n, n), Image.LANCZOS))
            weight = np.outer(w1, w1)[..., None]            # in the shifted frame
            total += np.roll(est * weight, (-dy, -dx), axis=(0, 1))
            src.unlink()
            tmp.unlink()
        if kind == "normals":
            v = total * 2 - 1
            total = (v / np.maximum(np.linalg.norm(v, axis=2, keepdims=True), 1e-6)) * 0.5 + 0.5
        to_img(total).save(work / f"{name}.png")


# ------------------------------------------------------------------ stage: finish

def saturation(x):
    return float((x.max(axis=2) - x.min(axis=2)).mean() / (x.max(axis=2).mean() + 1e-6))


def finish(work, a):
    size = CFG["texture_size"]
    src = arr(Image.open(work / "tile.png"))
    alb = arr(Image.open(work / "albedo_raw.png"))
    nrm = arr(Image.open(work / "normal_raw.png")) * 2 - 1

    # Colour. Removing the shading leaves large uneven patches and washed-out colour:
    # even out the patches, then bring the saturation back to what the source image had.
    if a.flatten > 0:
        low = wrap_blur(alb, alb.shape[0] / 8)
        flat = alb * (low.mean(axis=(0, 1), keepdims=True) / np.maximum(low, 1e-3))
        alb = alb * (1 - a.flatten) + flat * a.flatten
    if a.saturation_match > 0:
        k = 1 + (saturation(src) / max(saturation(alb), 1e-3) - 1) * a.saturation_match
        grey = alb.mean(axis=2, keepdims=True)
        alb = grey + (alb - grey) * float(np.clip(k, 0.5, 3.0))
    # The shadow-free colour has lost the dark cracks and cavities. Put a share of the source's fine
    # shading back (fine only: its brightness relative to its own blurred surroundings).
    if a.shading_keep > 0:
        lum = src.mean(axis=2, keepdims=True)
        fine = lum / np.maximum(wrap_blur(lum.repeat(3, axis=2), src.shape[0] / 40)[..., :1], 1e-3)
        alb = alb * (1 + (np.clip(fine, 0.3, 1.5) - 1) * a.shading_keep)
    alb = np.clip(alb, 0, 1)

    # Normal map. Marigold reads depth from shading; on a surface drawn flat (tiles, paving) it answers
    # "flat". Then fall back to treating brightness as height, which finds the gaps between the stones.
    marigold_p95 = float(np.percentile(np.degrees(np.arccos(np.clip(nrm[..., 2], -1, 1))), 95))
    normal_source = a.normal_source
    if normal_source == "auto":
        normal_source = "marigold" if marigold_p95 >= 8 else "brightness"
    if normal_source == "brightness":
        g = wrap_blur(src, 1.5).mean(axis=2)
        dx = np.roll(g, -1, 1) - np.roll(g, 1, 1)
        dy = np.roll(g, -1, 0) - np.roll(g, 1, 0)
        nrm = np.dstack([-dx * 8.0, dy * 8.0, np.ones_like(g)])   # green up, as Godot expects
    nrm[..., :2] *= a.normal_strength
    nrm /= np.maximum(np.linalg.norm(nrm, axis=2, keepdims=True), 1e-6)

    alb = wrap_resize(alb, size)
    nrm = wrap_resize(nrm * 0.5 + 0.5, size) * 2 - 1
    nrm /= np.maximum(np.linalg.norm(nrm, axis=2, keepdims=True), 1e-6)
    to_img(alb).save(work / "albedo.png")
    to_img(nrm * 0.5 + 0.5).save(work / "normal.png")

    # Preview: 2x2 tiles lit by a low light from the upper left, next to the two maps.
    light = np.array([-0.55, 0.55, 0.63], np.float32)
    light /= np.linalg.norm(light)
    lit = alb * (0.35 + 1.0 * np.clip((nrm * light).sum(axis=2, keepdims=True), 0, None))
    sheet = Image.new("RGB", (1536, 1024))
    sheet.paste(to_img(np.tile(lit, (2, 2, 1))).resize((1024, 1024), Image.LANCZOS), (0, 0))
    sheet.paste(to_img(alb).resize((512, 512), Image.LANCZOS), (1024, 0))
    sheet.paste(to_img(nrm * 0.5 + 0.5).resize((512, 512), Image.LANCZOS), (1024, 512))
    sheet.save(work / "preview.png")

    tilt = np.degrees(np.arccos(np.clip(nrm[..., 2], -1, 1)))
    scores = {"seam_albedo": seam_score(alb), "seam_normal": seam_score(nrm * 0.5 + 0.5),
              "repeat": repeat_score(alb), "normal_source": normal_source, "bump_deg_p95": round(float(np.percentile(tilt, 95)), 1),
              "mean_colour": [round(float(v), 3) for v in alb.mean(axis=(0, 1))]}
    warnings = []
    if scores["seam_albedo"] > 1.6:
        warnings.append("The colour image has a visible seam. Re-run with --from seamless (and a new --seed if it stays).")
    if scores["repeat"] > 0.4:
        warnings.append("The image repeats itself inside one tile. Expected for regular surfaces (planks, tiles); "
                        "for irregular ones (rock, grass) re-run with a new --seed.")
    if normal_source == "brightness" and a.normal_source == "auto":
        warnings.append("Marigold saw this surface as flat, so the normal map was made from brightness instead. "
                        "Fine for tiles and paving; for more depth, reword the prompt (chunky, deep gaps).")
    return scores, warnings


# ------------------------------------------------------------------ manifest + main

def load_manifest():
    p = project_path(CFG["manifest"])
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"textures": {}}


def save_manifest(m):
    p = project_path(CFG["manifest"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main():
    d = CFG["defaults"]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True, help="lowercase snake_case, e.g. grass, rock_wall")
    ap.add_argument("--prompt", help="the surface only, in plain words; style comes from style.txt")
    ap.add_argument("--seed", type=int, help="default: the texture's last seed, or a random one for a new prompt")
    ap.add_argument("--tile-m", type=float, help=f"metres one tile covers in the game (default {d['tile_m']})")
    ap.add_argument("--from", dest="start", choices=STAGES, default="image", help="start at this stage, reusing earlier files")
    ap.add_argument("--stop-after-image", action="store_true")
    ap.add_argument("--denoise", type=float, default=d["denoise"], help="how freely the seams are repainted (0.5-0.9)")
    ap.add_argument("--saturation-match", type=float, default=d["saturation_match"],
                    help="0 = keep the washed-out colour, 1 = as colourful as the source image")
    ap.add_argument("--flatten", type=float, default=d["flatten"], help="0-1, how strongly large light and dark patches are evened out")
    ap.add_argument("--shading-keep", type=float, default=d["shading_keep"],
                    help="0-1, how much of the source's fine shading (dark cracks) stays in the colour image")
    ap.add_argument("--normal-strength", type=float, default=d["normal_strength"], help="1 = as estimated, lower = flatter bumps")
    ap.add_argument("--normal-source", choices=["auto", "marigold", "brightness"], default="auto",
                    help="auto = Marigold, or brightness-as-height when Marigold sees the surface as flat")
    ap.add_argument("--status", choices=["needs_review", "approved", "rejected"], help="only set the manifest status and exit")
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    m = load_manifest()
    entry = m["textures"].get(a.id, {})
    if a.status:
        if not entry:
            raise PipelineError(f"No texture '{a.id}' in the manifest.", "Check the id with the manifest file.")
        entry["status"] = a.status
        if a.note:
            entry["note"] = a.note
        save_manifest(m)
        print(f"{a.id}: {a.status}")
        return 0

    work = project_path(CFG["work_dir"]) / a.id
    work.mkdir(parents=True, exist_ok=True)
    subject = a.prompt or entry.get("prompt")
    if not subject:
        raise PipelineError(f"'{a.id}' is new, so it needs --prompt.", "Describe the surface in plain words.")
    seed = a.seed
    if seed is None and subject == entry.get("prompt"):
        seed = entry.get("seed")  # same prompt: same image, unless a new --seed is given
    if seed is None:
        seed = random.randrange(1, 2 ** 31)
    prompt = compose_prompt(subject)
    start = STAGES.index(a.start)
    source_meta = {"prompt": prompt, "seed": seed, "size": CFG["generate_size"]}
    have_image = (work / "source.png").exists() and (work / "source.json").exists() and \
        json.loads((work / "source.json").read_text(encoding="utf-8")) == source_meta
    need = {"seamless": "source.png", "maps": "tile.png", "finish": "albedo_raw.png"}
    if start > 0 and not (work / need[a.start]).exists():
        raise PipelineError(f"Can't start at '{a.start}': {need[a.start]} is missing in {work}.", "Run without --from.")

    comfy_cfg = load_config()
    t0 = time.time()
    if start <= 2:
        with PipelineLock(project_path(comfy_cfg["work_dir"]) / ".pipeline.lock", f"texture:{a.id}",
                          on_wait=lambda h: stage(a.id, "queued", f"behind {h.get('id')}")):
            c = Comfy(comfy_cfg["comfy_url"])
            c.ping()
            if start == 0:
                if have_image:
                    log("Source image already exists for this prompt and seed; keeping it.")
                else:
                    stage(a.id, "1/4 image", f"seed {seed}")
                    gen_image(c, prompt, seed, work / "source.png")
                    (work / "source.json").write_text(json.dumps(source_meta), encoding="utf-8")
                if a.stop_after_image:  # nothing is recorded yet: the manifest only lists finished textures
                    stage(a.id, "image-ready", str(work / "source.png"))
                    return 0
            if start <= 1:
                stage(a.id, "2/4 seamless")
                make_seamless(c, Image.open(work / "source.png").convert("RGB"), prompt, seed, a.denoise, work).save(work / "tile.png")
            stage(a.id, "3/4 maps")
            make_maps(c, comfy_cfg, Image.open(work / "tile.png"), work)
            c.free_vram()

    stage(a.id, "4/4 finish")
    scores, warnings = finish(work, a)
    dest = project_path(CFG["textures_dir"]) / a.id
    dest.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in ("albedo", "normal"):
        shutil.copyfile(work / f"{name}.png", dest / f"{a.id}_{name}.png")
        files[name] = f"res://{CFG['textures_dir']}/{a.id}/{a.id}_{name}.png"
    entry.update({"prompt": subject, "seed": seed, "files": files,
                  "tile_m": a.tile_m or entry.get("tile_m") or d["tile_m"],
                  "settings": {"denoise": a.denoise, "saturation_match": a.saturation_match, "flatten": a.flatten,
                               "shading_keep": a.shading_keep, "normal_source": a.normal_source, "normal_strength": a.normal_strength},
                  "scores": scores, "status": "needs_review"})
    entry.pop("note", None)
    m["textures"][a.id] = entry
    save_manifest(m)
    summary = {"id": a.id, "seed": seed, "files": files, "tile_m": entry["tile_m"], "uv1_scale": round(1 / entry["tile_m"], 4),
               "scores": scores, "warnings": warnings, "preview": str(work / "preview.png"), "seconds": round(time.time() - t0)}
    (work / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for w in warnings:
        print("WARNING: " + w)
    print("RESULT " + json.dumps(summary))
    stage(a.id, "done")
    return 0


if __name__ == "__main__":
    run_main(main)
