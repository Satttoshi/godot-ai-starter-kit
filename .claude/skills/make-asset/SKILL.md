---
name: make-asset
description: DEPRECATED, do not use. 3D models now come from the godot-kit:meshy-asset skill (Meshy MCP, paid subscription). Never pick this skill for a new prop, model or 3D asset; run it only if the user explicitly asks for the old local pipeline by name. Old description: Generate game-ready 3D props for this Godot game from a plain-language description, through a local ComfyUI (Z-Image Turbo text-to-image, then TRELLIS.2 image-to-3D) and headless Blender, landing a GLB in res://assets/props/ plus a manifest entry. Use whenever the user asks for a prop, a model, a 3D asset, furniture, a machine, clutter, or a batch of assets for the game, or wants to redo, retry, approve or review a generated asset or a contact sheet. Static props only (no rigging or animation).
---

# make-asset: plain words → game-ready prop in Godot

> **DEPRECATED (2026-12-21). Do not use this skill.** 3D models are now made with the **`meshy-asset`**
> skill (Meshy through the `mcp__meshy__*` MCP tools, on a paid subscription). The local ComfyUI → TRELLIS.2 → Blender
> pipeline below is kept only for reference and for props it already made; don't start new props
> with it, and don't fix or extend it. Run it only if the user explicitly asks for this old pipeline.
> It is not part of the godot-kit plugin; `make-texture` (in the plugin) has its own copy of the ComfyUI client.

The user is a beginner with 3D and Blender. They can't debug meshes, so **you** run the pipeline,
judge the result, and explain any failure in plain words with a concrete next step. Never ask them
to fix a mesh by hand.

Everything is plain scripts in `.claude/skills/make-asset/scripts/` (run them with `python`, from any
directory). Your job: pick sensible parameters, run the scripts, look at the images, decide, report.

## Files

| Path | What |
|---|---|
| `assets/props/manifest.json` | The asset list the game reads. Edited **only** through `manifest.py` / `make_asset.py`. |
| `assets/props/<id>/<id>.glb` | Final prop (Godot also extracts its textures next to it). |
| `.claude/skills/make-asset/style.txt` | Shared style text wrapped around every prompt. Change it only when the user asks for a different look; it changes ALL future props. |
| `.claude/skills/make-asset/config.json` | Tool paths, ComfyUI URL, defaults, max_attempts (3). Per-machine overrides go in `config.local.json`. |
| `.dump/make-asset/<id>/attempt-N/` | image.png, raw.glb, final.glb, thumbs/preview.png, report.json, summary.json, logs. |
| `.dump/make-asset-skill/wip.md` | Issue log for this skill. **Append any problem, workaround or user feedback you hit.** |

## Before the first run in a session

1. ComfyUI must be running: `curl -s http://127.0.0.1:8188/system_stats`. If not, ask the user to start Comfy Desktop.
2. Nothing else heavy on the GPU/RAM. The 3D step wants roughly 8–10 GB of free system RAM on top of what ComfyUI holds.
   Low free RAM is not a reason to stop: just run, because a failure costs little and isn't counted as an attempt. Only if a
   run actually fails with "ran out of system RAM" should you ask the user to close programs (see the error text).
3. If a run complains about missing node types or files, run `python build_workflows.py` once (ComfyUI was updated).

## Choosing parameters

- **id**: stable lowercase snake_case, e.g. `crt_monitor`, `oil_barrel`. Never rename an existing id (the game refers to it).
  If an id exists and the user wants a *different* object, pick a new id.
- **prompt**: the object only, in plain words ("an old CRT computer monitor"). Style, camera, background and lighting
  come from style.txt; don't repeat them. Add distinguishing details only if the user gave them.
- **height** (metres, real-world): typical values: mug 0.12, book stack 0.25, potted plant (desk) 0.35,
  CRT monitor 0.4, desk lamp 0.45, stool 0.45, desk 0.75, chair 0.9, barrel 0.9, floor lamp 1.6, vending machine 1.8,
  server rack 2.0. Ask only if the object's size is truly ambiguous.
- **Characters and toys** (anything with a face): the 3D step smears small, high-contrast face details and copies
  front features onto the back. Ask for big, bold, simple features: "two simple solid black dot eyes", no eye
  highlights, no tiny details, a symmetric pose facing the camera.
- **shape** (`hard` or `soft`, remembered per asset): `hard` (default) keeps edges straight and crisp, for furniture,
  machines, boxes, barrels. Use `--shape soft` for organic things (characters, toys, plants, cushions), where `hard`
  can leave jagged creases. For `hard`, ComfyUI also saves its own crease-keeping low-poly mesh (`shape.glb`) and
  Blender uses that as the game model; for `soft`, Blender simplifies the master itself. So hard → soft later is
  `--from-raw --shape soft` (no GPU time), but soft → hard needs a new full attempt (there is no `shape.glb`).
- **normal-strength** (0–1, how strongly the baked surface bumps show; remembered per asset): leave the default
  (0.4) for hard-surface props, so vents and grooves still read without flat faces looking crumpled. Pass
  `--normal-strength 0` for characters, toys and anything meant to be smooth. Changing it later needs only
  `--from-raw --normal-strength N` (no GPU time).
- **collision** (`trimesh`, `convex` or `none`, remembered per asset): every prop gets a collision body so the
  player can't walk through it. Leave the default `trimesh` (the exact visible shape: you can stand on a couch seat
  or pass between table legs). Use `convex` (one simple hull, gaps filled in) for small clutter or anything that
  should later be pushed around as a physics object, and `none` for things to walk through (grass, hanging cables).
  Changing it later is instant: `python collision.py --id <id> --collision convex` (no GPU, no Blender).
- **tris** (triangle budget): small clutter 1500, furniture 4000 (default), large machines 6000. Don't exceed 8000.
  ComfyUI delivers a full-detail master (`raw.glb`, about 700,000 triangles); Blender makes the game model from it
  and transfers the textures. So a different budget later is `--from-raw --tris N` (under a minute, no GPU) for
  `soft` props. A `hard` prop's `shape.glb` is fixed at the budget it was made with: a lower budget trims it in
  Blender (edges get a little softer), a higher one needs a new full attempt. Props made before this step have a
  low-poly `raw.glb` and keep their old finish on `--from-raw`.

## Running one prop

Long steps survive terminal crashes only when started detached. Always use `run_detached.py`:

```
cd .claude/skills/make-asset/scripts
# 1. Reference image only (about 8 s), so it can be checked before spending 12 GPU-minutes
python make_asset.py --id oil_barrel --prompt "a dented metal oil barrel" --height 0.9 --tris 4000 --stop-after-image
```
Look at `.dump/make-asset/<id>/attempt-N/image.png` (Read tool). **Image check:** exactly one whole object,
nothing cropped, three-quarter view from above, plain background, no text, recognisably the requested thing.
If it fails, re-run the same command with `--seed <new random number>` (or reword the prompt); image-only
retries are free. **Stop after about 4 image tries:** if one specific detail never shows up (e.g. "dented":
surface damage tends to come out painted on, not as real shape, partly because style.txt asks for chunky
simplified shapes; exact counts like "three legs" are unreliable too), take the best image that is clearly the right object, and mention the missing detail in
the review note and to the user. Once it passes:

```
python run_detached.py --log ../../../../.dump/make-asset/oil_barrel/run.log -- make_asset.py --id oil_barrel --resume
```
(`--log` is relative to the current directory. Each launch starts a fresh log; the previous one is kept as `run.prev.log`.)
The 3D step usually takes 10–20 minutes. The log ends with one of:
- `RESULT {json}` and `PIPELINE_EXIT 0`: success, go judge it;
- a `FAILED:` / `TRY:` block and `PIPELINE_EXIT 2`: a known problem, explained in plain words, so act on the TRY line;
- a Python traceback and `PIPELINE_EXIT 1`: a crash in the scripts themselves. Check `python status.py` (ComfyUI idle?),
  then retry once with `--resume`; if it crashes again, stop, tell the user, and log it in the WIP file.

### Progress updates (cheap)

Every run prints one-line markers: `STAGE <id> 1/4 image`, `2/4 3d-model`, `3/4 blender`, `4/4 godot`, then
`done` / `failed` / `image-ready` (and `queued` if it waits for another prop). Watch **only those lines**, never tail the whole log. Use a Monitor on
`tail -n0 -F <log> | grep --line-buffered -E "^STAGE|^FAILED:|^TRY:|^PIPELINE_EXIT"`, or a background Bash
`until grep -q PIPELINE_EXIT <log>; do sleep 15; done; grep -E "^(STAGE|FAILED:|TRY:|RESULT)" <log> | tail -8`.
On each STAGE event, give the user **one short line** ("crt_monitor: 3D model started, about 12 min"); don't add commentary.
Only read summary.json and the images at `done`.
When the user asks "what's the status?", run `python status.py --active` (one line per prop) and relay it.

### Always say what is running (the status footer)

The user can't tell from the chat whether a job is still running in the background, so **end every message in a
make-asset session with this footer**, also when the message is about something else:

```
**Running now:** couch, 3D model, 7 of about 10–20 min. I'll report when it finishes.
**Waiting on you:** nothing
```

- Fill it from `python status.py --active` (its `RUNNING NOW` block), run fresh in the same turn. Never fill it
  from memory: another Claude session may have started or finished a job.
- Nothing running → `**Running now:** nothing. No GPU work is pending.` Say this explicitly; silence reads as "maybe".
- If you end your turn while a job runs, you must have a Monitor or background watcher on its log (see above) and say
  so ("I'll report when it finishes"). If you have none, say "I'm not watching this; ask me for the status".
- `Waiting on you` lists decisions only the user can make (approve a prop, close programs, pick an option), else "nothing".

The same information is always visible without asking: the status line at the bottom of every Claude terminal in
this project (`statusline.py`, set in `.claude/settings.local.json`) shows the running job, its step and minutes,
jobs finished in the last 15 minutes and props waiting for review, refreshed every 10 s. It only knows about jobs
started through `run_detached.py` (which registers them in `.dump/make-asset/.jobs/`), so **start every long step
with `run_detached.py`, experiments and one-off scripts included**. A ComfyUI job nobody registered shows as
"ComfyUI is busy with a job the pipeline didn't start".

**Only one pipeline at a time.** A lock (`.dump/make-asset/.pipeline.lock`) makes a second run, even from another
Claude session, wait with `STAGE <id> queued behind <other>`. Still run batch props one after another yourself rather
than launching them all at once, and never edit the pipeline scripts while a run is active (it can load a half-written file).

If the terminal or Claude Code crashed mid-run: `make_asset.py --id <id> --resume` (detached as above).
It skips finished stages and re-attaches to a 3D job that is still running in ComfyUI.

## Judging the result

Read `thumbs/preview.png` (2×2: front three-quarter, back three-quarter, level side view, top; lit by a room
environment so gloss and surface bumps are visible) and compare it with
`image.png` and the prompt. Also read `summary.json` (`warnings`, `parts`, `size_m`).

Pass only if **all** hold:
- **One coherent object** that is clearly the requested thing, with its key parts present (legs, screen, lid...).
- **Upright**: the level side view shows it standing straight on the floor, not tilted or lying down.
- **Not melted**: edges and parts read clearly; no blobby or merged legs or handles, no holes where solid surfaces should be.
- **No background fused on**: no floor slab, backdrop wall or plate stuck to it; no floating fragments
  (`parts.count` should usually be 1; `largest_share` below 0.85 means floating junk).
- **Surfaces read right**: the preview is lit by a room, so glass and smooth plastic should show clean reflections.
  Crumpled or wrinkled reflections on a flat face, or pebbly skin on something meant to be smooth, is a fail.
- **Edges**: where the real object has straight, crisp edges (boxes, screens, furniture), they aren't visibly wavy.
- **Front matches `image.png`**: faces, screens, labels and other details are where the reference image has them
  and aren't smeared.
- **Back is clean**: no front features (eyes, blush, logos) repeated on the back, no garbled strips or patches.
- **Fits the style** of the other props (chunky, lightly used, matte-ish, muted colours).

Pass → `python manifest.py set-status --id <id> --status approved`.

Fail → `python manifest.py set-status --id <id> --status rejected --note "<why>"`, then retry:
- shape wrong but image was good → new `--seed` (new image too), same prompt;
- edges wavy or melted on a boxy object → check it ran with `--shape hard`; jagged creases on an organic one → `--shape soft`;
- image itself misled the 3D model (odd angle, clutter, thin parts) → reword the prompt to be simpler or more concrete
  (e.g. "with thick legs", "solid, no glass");
- Blender or Godot numbers wrong (height, origin) but the shape is fine → `--from-raw` (no GPU time).

**Stop after 3 full attempts.** The script refuses a 4th and marks the asset `flagged`. Then stop spending GPU
time: show the user the previews of all attempts, say in one or two sentences what kept going wrong, and
suggest options (simpler wording, different object, accept the best attempt). Use `--force` only if the user says so.

## Batches

1. Agree ids, prompts and heights (pick sensible defaults yourself; list them in one short message, don't interrogate).
2. Do the image check for all props first (fast), then run the 3D steps **one at a time**.
3. After all are done: `python contact_sheet.py --ids a,b,c`. Tiles are scaled to fill, so they don't show relative size:
   mention the heights in your summary. It prints `CONTACT_SHEET <path>`. Read it, judge every prop,
   and give the user the contact-sheet path plus a one-line verdict per prop. Retries follow the rules above.

## Reporting to the user

- **Show the result in Godot, not as images.** The user judges props as 3D objects in the scene
  (keep a showcase scene for this, `res://test_scene.tscn`: a floor, a light and the props side by side, not part
  of the game; build it through the editor the first time a prop is made); previews are for your own checking.
- **Re-made prop + open editor = stale view.** After an existing prop is regenerated, the open editor can show the
  old textures on the new mesh (it looks badly broken) until the editor is restarted. A full `editor_refresh` did not
  fix it; the running game is correct. Tell the user to restart Godot before they judge a re-made prop.

- **Collision comes with the prop.** The GLB's mesh node is named `<id>-col` (or `-convcol`), which makes Godot's
  importer add `StaticBody3D > CollisionShape3D` under the mesh. Nothing needs adding in the scene; don't add
  collision nodes by hand next to a prop instance. To check it, turn on Debug → Visible Collision Shapes and run.

- On success: the res:// path, height, triangle count, and your verdict in plain words, plus the preview path.
- On failure: relay the script's `FAILED:` and `TRY:` lines in plain words and say what you'll do next or what you
  need from them. Don't paste stack traces unless asked.

## Boundaries

- Don't modify game scenes or scripts; this skill only creates prop files, the manifest and its own files.
- Don't download models or install software without asking.
- Don't edit `workflows/*.json` by hand: regenerate them with `build_workflows.py`.
- Record new problems, workarounds and user feedback in `.dump/make-asset-skill/wip.md`.

## Script reference

| Script | Purpose |
|---|---|
| `make_asset.py` | Whole pipeline for one id (`--help` for flags). |
| `run_detached.py --log L -- <script> args` | Run any script detached from the terminal. |
| `manifest.py list / show / set-status / reset-attempts` | Read or update the manifest. `reset-attempts` only when the user asks for more tries. |
| `contact_sheet.py --ids a,b` or `--status needs_review` | Labelled grid of previews. |
| `build_workflows.py` | Rebuild the frozen ComfyUI workflows from the built-in templates (after ComfyUI updates). |
| `collision.py --id X [--collision trimesh\|convex\|none]` | Set or change a finished prop's collision (renames the mesh node in the GLB; Godot re-imports). |
| `status.py [--active]` | What is running now, what finished in the last hour, one line per prop, ComfyUI busy or idle. |
| `statusline.py`, `jobs.py` | The Claude Code status line and the job registry behind it. |
| `gen_image.py`, `gen_model.py`, `godot_check.py` | Single stages, for debugging. |
| `blender_finish.py`, `blender_contact_sheet.py` | Run inside Blender; called by the scripts above. |
