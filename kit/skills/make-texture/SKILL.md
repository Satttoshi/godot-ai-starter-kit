---
name: make-texture
description: Generate tileable surface textures for this Godot game from a plain-language description (grass, rock wall, stone blocks, wood planks, dirt, sand, snow, bricks, moss), through a LOCAL ComfyUI that must be installed on this computer (optional; skip on computers without it) (Z-Image Turbo for the image and the seam repaint, Marigold V2 for the normal map and the shadow-free colour), landing a colour image and a normal map in res://assets/textures/ plus a manifest entry, then putting them on a material. Use whenever the user asks for a texture, a surface, a material, "make the ground / walls / blocks look like X", says a surface looks flat, boring, stretched, blurry or repetitive, or wants an existing texture changed, redone, approved or reviewed. Flat repeating surfaces only; for objects use the meshy-asset skill (make-asset is deprecated).
---

# make-texture: plain words → a surface in the game

The user is a beginner with textures and materials. **You** run the pipeline, judge the result and explain
problems in plain words. Never ask them to edit an image by hand.

One script does the work: `${CLAUDE_SKILL_DIR}/scripts/make_texture.py` (run with `python`, or `python3` on
macOS, from the game folder; it restarts itself under ComfyUI's Python because it needs numpy and Pillow). It has its
own ComfyUI client (`scripts/comfy/`) and a lock, so only one texture uses the GPU at a time.

**Optional.** This is the one skill that needs a local ComfyUI with its models (and a big graphics card). On a
computer without it, say so and stop; don't install ComfyUI unasked. Machine settings go in
`~/.claude/godot-kit/machine.json`: `comfy_url` (default `http://127.0.0.1:8188`), `comfy_python` (the Python of the
ComfyUI install) and, if the templates aren't found, `comfy_templates_dir`. The picture workflow is rebuilt from the
local ComfyUI with `python "${CLAUDE_SKILL_DIR}/scripts/comfy/build_workflows.py"` (it is kept per computer).

## What a texture is here

Two images per surface, both 1024 px and tileable (the left edge continues at the right edge, top at bottom):

- `<id>_albedo.png`: the colour, with light and shadow removed, so the game's own lights do all the shading.
- `<id>_normal.png`: the bumps. It tells the game's lights where cracks and edges are. This is what makes a
  surface react to a torch or a low sun instead of looking like wallpaper.

They go on a `StandardMaterial3D` with **world triplanar mapping**: the texture is projected at a fixed size in
metres, so blocks of any size get the same grain and neighbouring blocks continue each other's pattern.

## Files

| Path | What |
|---|---|
| `assets/textures/<id>/` | The two PNGs the game uses (plus Godot's `.import` files; commit those too). |
| `assets/textures/manifest.json` | Prompt, seed, tile size, settings, scores and status per texture. Written only by the script. |
| `world/materials/*.tres` | The materials that use the textures (the folder is made with the first material). Edited through the editor tools, see below. |
| `.claude/game/make-texture/style.txt` (kit default: `${CLAUDE_SKILL_DIR}/style.txt`) | Shared style text around every prompt. Change it only when the user wants a different look; it changes ALL future textures. |
| `.claude/game/make-texture/config.json` | This game's changes to the defaults in `${CLAUDE_SKILL_DIR}/config.json` (sizes, defaults). |
| `.dump/make-texture/<id>/` | `source.png`, `tile.png`, raw maps, `preview.png`, `summary.json`. |

## Before the first run in a session

1. ComfyUI must be running: `curl -s http://127.0.0.1:8188/system_stats`. If not, ask the user to start Comfy Desktop.
2. Another texture may hold the GPU lock; a texture run waits for it by itself, but say so.
3. The Marigold step loads a 20 GB model and fills the 16 GB graphics card almost completely. If a run sits in
   `3/4 maps` for more than five minutes, the card has overflowed (the running game, a second ComfyUI job or
   another GPU program). It still finishes, slowly. Stop the game before a run.

## Choosing parameters

- **id**: lowercase snake_case, named after the surface, not the place it is used: `grass`, `rock_wall`,
  `stone_block`, `wood_planks`. Never rename an existing id.
- **prompt**: the surface only, in plain words. Style, camera and lighting come from `style.txt`. What works:
  - Say what it is made of and how the pieces sit: "densely packed chunky angular rock slabs and boulders of
    mixed sizes with deep cracks between them".
  - Ask for **depth** in words: chunky, bulging, bevelled, deep gaps, carved. Without depth the normal map comes
    out flat.
  - Give the colour as one plain word pair at the end ("grey-brown stone", "fresh green").
  - Ground surfaces: write "in a bird's-eye view from exactly straight above" and "nothing seen from the side".
    Plain "seen from above" is not enough: grass then comes out as tufts drawn from the side, all leaning one
    way, and the ground only looks right from one direction. Ask for short, low things ("short mown lawn, tiny
    blades lying in every direction"), not tall tufts.
  - **Never** write seamless, tileable, repeating or pattern (the image then repeats itself inside the tile), and
    never clay (you get a clay tile with a border).
- **tile-m**: metres one tile covers in the game. Fine detail 2 (wood planks, grass), stone blocks 3, big rock 4. Too small
  shows repetition, too large looks blurry up close.
- **Colour that carries meaning** (a red danger zone, a teal side path): don't generate a red texture. Use a neutral
  texture and keep the colour as the material's tint (see "Putting it on a material").

## Running

```
# 1. Source image only (6-10 s), so it can be checked first. Try 2-3 seeds and pick.
python "${CLAUDE_SKILL_DIR}/scripts/make_texture.py" --id rock_wall --prompt "a natural rock cliff wall: ..." --seed 101 --stop-after-image
```

Read `.dump/make-texture/<id>/source.png`. **Image check:** the surface fills the whole frame, no border or
background, seen flat (no horizon, no strong perspective), details spread evenly with no single eye-catching
feature, shapes have visible depth, and the style fits the props (chunky, matte, muted warm colours). If it fails,
try another `--seed` or reword. Image-only tries are free; stop after about five and tell the user what keeps
going wrong.

```
# 2. The rest (1-3 minutes). Same id, prompt and seed: the checked image is kept.
python "${CLAUDE_SKILL_DIR}/scripts/make_texture.py" --id rock_wall --prompt "a natural rock cliff wall: ..." --seed 101 --tile-m 4
```

The output has `STAGE <id> 1/4 image`, `2/4 seamless`, `3/4 maps`, `4/4 finish`, `done`, then `WARNING:` lines
and one `RESULT {json}`. A failure prints `FAILED:` and `TRY:` in plain words.

Redo part of it without starting over:

| Want | Command |
|---|---|
| Different seams, same image | `--from seamless` (add `--denoise 0.5` for a gentler repaint, `0.85` for a freer one) |
| New maps from the same tile | `--from maps` |
| Colour or bump strength only (instant, no GPU) | `--from finish` with any of the options below |

Finish options: `--saturation-match` (0 washed-out … 1 as colourful as the source, default 1), `--flatten` (0–1,
evens out large light and dark patches, default 0.7), `--shading-keep` (0–1, how dark the cracks stay in the
colour image, default 0.4), `--normal-strength` (1 as estimated, lower is flatter), `--normal-source`
(`auto`, `marigold`, `brightness`).

## Judging the result

Read `.dump/make-texture/<id>/preview.png`: on the left the texture repeated 2×2 under a low light from the upper
left, on the right the colour image and the normal map. Read the scores in the `RESULT` line.

Pass only if **all** hold:

- **No seams**: in the 2×2 view you can't find the lines where the tiles meet. `seam_albedo` and `seam_normal`
  should be below about 1.5.
- **No patch that looks pasted in**: the repaint works on a cross and two small round spots. If a spot has a
  different grain or colour than its surroundings, re-run `--from seamless` with `--denoise 0.5`, or a new seed.
  Fine, noisy surfaces (grass, moss, gravel) usually need 0.5; chunky ones (rock, bricks) are fine at the default.
- **No direction**: a ground texture must look the same from every side. Tufts, blades or shadows that all point
  one way fail, even if the picture looks nice.
- **Not obviously repeating**: for irregular surfaces `repeat` should be below 0.4. For planks, bricks and tiles
  a high value is normal, because the surface is regular.
- **Bumps look right under the light**: raised things are lit on the upper left and dark on the lower right. If
  it looks inside-out (dents where stones should be), the normal map is flipped: stop and log it, don't ship it.
- **No painted-in light**: the colour image (top right) should look evenly lit. Strong shadows on one side of
  every stone mean the shading was not removed: lower `--shading-keep`.
- **Fits the props and the other textures**: same chunky, matte, muted look. Not photographic.

`normal_source: brightness` in the scores means Marigold saw the surface as flat (it happens with tiles and
paving drawn without depth) and the script fell back to a simpler method. That is fine for flat paving. For more
depth, reword the prompt with chunky, bulging, deep gaps.

Pass → `python "${CLAUDE_SKILL_DIR}/scripts/make_texture.py" --id <id> --status approved`.
Fail → `python "${CLAUDE_SKILL_DIR}/scripts/make_texture.py" --id <id> --status rejected --note "<why>"`, then retry as above.
**Stop after three full attempts** and show the user what kept going wrong.

## Putting it on a material

Materials live in `world/materials/`. Use the editor tools (the `resource_io` group: `resource_write`), not a text
editor. Call `editor_refresh` first so Godot has imported the new PNGs.

```
resource_write  file_path: res://world/materials/rock.tres
properties:
  albedo_texture:  {"type": "Resource", "path": "res://assets/textures/rock_wall/rock_wall_albedo.png"}
  normal_enabled:  true
  normal_texture:  {"type": "Resource", "path": "res://assets/textures/rock_wall/rock_wall_normal.png"}
  uv1_triplanar:   true
  uv1_world_triplanar: true
  uv1_scale:       {"type": "Vector3", "x": 0.25, "y": 0.25, "z": 0.25}     # 1 / tile_m, from the RESULT line
  albedo_color:    "#ffffff"                                                 # or a tint
```

- **Value formats matter.** Colours must be `"#rrggbb"` and vectors `{"type": "Vector3", "x": .., "y": .., "z": ..}`.
  Other spellings are accepted without an error and save zeros (a black material). Read the `.tres` afterwards and
  check `albedo_color` and `uv1_scale`.
- **Tint.** `albedo_color` multiplies the texture, so it can only darken. White keeps the texture as it is. For a
  gameplay colour on a neutral texture use a light, saturated tint (for example `#ff9a8c` for red).
- **Things that move** (moving platforms) need `uv1_world_triplanar: false`, or the texture slides over them.
- Godot switches the PNGs to compressed, mipmapped 3D textures by itself the first time a 3D material uses them.
  Nothing to set by hand.

Then check it in the running game (`game_start`, `runtime_screenshot`). If the game has a save file, follow
the save rule in CLAUDE.md before the playtest. Look at a wall and a floor, close and far: grain size right, no
stretching, edges still easy to see. If a busy texture hides edges the player needs, lower its contrast (`--shading-keep 0.2`,
`--normal-strength 0.7`), not the gameplay colours.

**A re-made texture can look wrong in the open editor** (old image on screen) until the editor is restarted. The
running game is correct.

## Reporting to the user

- Show the result in the game, not as images. Previews are for your own checking.
- Say which material got which texture and the tile size, and name anything that still looks off.
- Commit the PNGs, their `.import` files, the manifest and the changed materials together, one commit per
  logical change.

## Boundaries

- This skill changes textures, the manifest, materials in `world/materials/` and its own files. It does not
  change scenes or scripts.
- Don't download models or install ComfyUI nodes without telling the user what and how big.
- No paid services for textures (user decision, 2026-11-29). ComfyUI's "Patina" material nodes are paid: don't use them.
  The one paid service in this setup is Meshy, for 3D models only, through the `meshy-asset` skill.
- Don't edit the pipeline script while a run is active.
- Log new problems and workarounds in `.dump/make-texture/wip.md`.

## How it works (for debugging)

1. **Image.** Z-Image Turbo at 1280 px. At 1024 px and below it often repeats the upper half of a texture in the
   lower half; at 1280 it doesn't.
2. **Seamless.** The image is shifted by half, so its seams form a cross in the middle. Z-Image repaints the
   cross (`SetLatentNoiseMask`), leaving the last bit at the border untouched so the border still matches. A
   second shift brings those leftover bits inside, and they are repainted as two small spots, more gently.
3. **Maps.** Marigold V2 estimates normals and shadow-free colour. It doesn't know the image repeats, so each is
   estimated four times on shifted copies and blended, each estimate counting only away from its own border.
   Models: `qwen_image_edit_2509_int8_convrot` plus the `marigold_v2_normals` and `marigold_v2_albedo` LoRA, VAE
   and conditioning files, from `Comfy-Org/marigold-v2-0` on Hugging Face (about 24.5 GB in `D:\Comfy\models\`).
4. **Finish.** Even out colour patches, restore saturation, put a share of the fine shading back for the
   cracks, resize to 1024 px with wrap-around, write the preview and the scores.
