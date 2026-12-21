---
name: meshy-asset
description: Make 3D models for this Godot game with Meshy (the mcp__meshy__* tools, paid subscription) and land them game-ready in the project. Props (furniture, machines, pickups, clutter, scenery, any static object) become a GLB in res://assets/props/ with real-world size, origin on the floor and collision; characters and creatures are rigged and animated (walk, run, idle, wave, jump, attack, custom motions from words) and land in res://assets/characters/ with one AnimationLibrary per clip. Use whenever the user asks for a 3D model, prop, asset, object, character, creature, enemy, NPC, rig, skeleton or animation, a batch of assets, or wants a model redone, resized, remeshed, retextured, rigged, animated, approved or reviewed. Always use this skill rather than calling the Meshy tools directly, and never the deprecated make-asset skill.
---

# meshy-asset: plain words → game-ready model in Godot

Meshy makes the model **the way Meshy intends**: at the game's triangle budget, sized by Meshy (`resize_model`),
rigged and animated by Meshy. **This skill makes it fit the game**: one art style for every model, a credit budget, a
record of every paid call, collision, animation libraries, and a check in Godot. No 3D program is involved; the
finishing scripts never change Meshy's mesh or textures. The user is no 3D artist: **you** run it, judge the result and explain any
failure in plain words with a next step. Never ask them to fix a mesh by hand.

Meshy's own MCP instructions (model choice, polling, prices) still apply; this file adds the game's rules on top
and, where they differ, wins (it was written for this project with the user).

## Files

| Path | What |
|---|---|
| `.claude/game/meshy-asset/style.txt` (the kit's default: `${CLAUDE_SKILL_DIR}/style.txt`) | The art style wrapped around every reference picture (`[prop]`, `[character]`). **Per game**: agree it with the user before the first model; it changes every later model. |
| `.claude/game/meshy-asset/config.json` | This game's changes to the defaults in `${CLAUDE_SKILL_DIR}/config.json` (spending limits, Meshy models, budgets), merged key by key. The Godot path is per computer, in `~/.claude/godot-kit/machine.json`. |
| `${CLAUDE_SKILL_DIR}/scripts/` | `prompt.py`, `ledger.py`, `fetch.py`, `finish_prop.py`, `finish_character.py`, `godot_check.py`, `manifest.py`. Run with `python` (`python3` on macOS) from the game folder. |
| `assets/models.json` | Manifest of every Meshy model: kind, status, path, size, triangles, clips, and the Meshy task ids (so a model can be re-downloaded, remeshed or re-rigged without paying again). Edit only through the scripts. |
| `assets/props/<id>/<id>.glb` | A finished prop. |
| `assets/characters/<id>/<id>.glb`, `anims/<clip>.glb` | A rigged character and its clips. |
| `.dump/meshy-asset/<id>/` | Downloads (`image.png`, `model.glb`, `thumb.png`, rigs and clips). |
| `.dump/meshy-asset/ledger.json` | Every paid Meshy call: credits, request_id, task_id, status. |
| `.dump/meshy-asset-skill/wip.md` | Issue log. **Append any problem, workaround or user feedback you hit.** |

Needs: the Meshy MCP connected, Godot, Python. Works on Windows and macOS; the Godot path is in `~/.claude/godot-kit/machine.json` (`kit.py setup` finds it).

## Money: credits, downloads and the ledger

- **Say before you spend**, in one line: the step, the models and the credits ("oil_barrel: picture 6 + model
  20 + size 1 credits"). Prices come from `mcp__meshy__get_balance` (check it once per session; it also shows the balance).
- **Ask before you spend** only when `python "${CLAUDE_SKILL_DIR}/scripts/ledger.py" check --id <id> --credits <n>` answers `ASK`: more than
  `spending.ask_above_credits_per_asset` on one model, or more than `ask_above_credits_per_session` within 12 hours.
  Below that, a model the user asked for goes ahead without a question. Also ask before anything the user didn't
  ask for that costs credits (a second variant "just to compare", a re-rig, Ultra geometry).
- **Downloads**: with `spending.downloads_preapproved` true (the plan has unlimited downloads), download the files
  you need without asking; Meshy's "ask before download_model" is answered by this setting. If it is false, or
  `get_balance` shows a download limit, ask and say how many are left.
- **Every paid call goes through the ledger**, before it is made:
  ```
  python "${CLAUDE_SKILL_DIR}/scripts/ledger.py" start --id oil_barrel --step model --credits 20     # prints the request_id
  # call the Meshy tool with exactly that request_id, then:
  python "${CLAUDE_SKILL_DIR}/scripts/ledger.py" task --request <request_id> --task <task_id>
  python "${CLAUDE_SKILL_DIR}/scripts/ledger.py" done --request <request_id> [--failed]
  ```
  Steps: `image`, `model`, `texture`, `remesh`, `resize`, `rig_check`, `rig`, `animate`, `motion`.
- **A call whose result you don't know is never re-sent with a new request_id** (that pays twice). After a crash,
  a timeout or a lost context: `python "${CLAUDE_SKILL_DIR}/scripts/ledger.py" show --open`, then `get_task` its task_id, or re-send the same call
  with its old request_id (it answers from the first call, free).
- **Max 3 full model attempts per id** (`manifest.py attempt` counts them and refuses the 4th, marking the model
  `flagged`). Then stop: show the user the attempts, say what kept going wrong, offer options. `--force` only if
  they say so. Reference pictures don't count; stop after about 4 of them per model anyway.

## Choosing what to make

- **id**: lowercase snake_case, stable (`oil_barrel`, `jogger_ghost`). Never rename one the game uses; a different
  object gets a new id.
- **kind**: `prop` for anything that doesn't move by itself (also doors and chests: animate those in Godot).
  `character` for anything with limbs that walks, runs or gestures. Meshy rigs humanoids (`biped`) and four-legged
  animals (`quadruped`); anything else (snakes, birds, blobs, ghosts without legs) stays a prop and moves in
  Godot (tweens, AnimationPlayer on the node), or ask the user.
- **subject**: the object in plain words, with distinguishing details only if the user gave them. Style, camera,
  background and pose come from `style.txt`; don't repeat them.
- **height** (metres, real world): mug 0.12, potted plant 0.35, stool 0.45, desk 0.75, chair 0.9, barrel 0.9,
  door 2.0, adult 1.75, child 1.2, dog 0.6. Ask only if the size is truly unclear (a "toy" vs a "statue").
- **triangle budget** (`config.json` → `defaults.tri_budget`): clutter 1500, props 4000, large props 6000,
  characters 8000. Pass it as Meshy's `target_polycount`, so the model is made at that size.
- **collision** (props): `trimesh` (default, the exact shape: you can stand on a couch seat), `convex` (one simple
  hull, for small clutter and anything that becomes a physics object), `none` (walk-through: grass, cables).
- **Hero assets** (a centrepiece seen up close, a cutscene prop): geometry `latest` with texture `meshy-7` (PBR)
  instead of the game-asset pair, at a higher budget. Costs more; say so.

Models come from `config.json` → `meshy`: props `meshy-smart-topology-latest` + `topology triangle` +
`texture_model meshy-n1`; characters `meshy-t2.5` + `pose_mode t-pose` + `meshy-n1`, skeleton `mixamo`.

## A prop, step by step

```
python "${CLAUDE_SKILL_DIR}/scripts/prompt.py" --kind prop --subject "a dented metal oil barrel"
```
1. **Reference picture.** `ledger.py start --step image`, then `mcp__meshy__text_to_image` (prompt as printed,
   `ai_model` from config, the request_id), `ledger.py task`, then `get_task` with `wait_seconds 45` until done.
   `python "${CLAUDE_SKILL_DIR}/scripts/fetch.py" --id <id> --url <image_urls[0]> --name image.png` and **look at it** (Read).
   **Image check:** exactly one whole object, nothing cropped, plain background, no text, recognisably the request,
   in the game's style. Fail → new picture (reword if needed). Pictures are cheap; models aren't.
2. **Count the attempt:** `python "${CLAUDE_SKILL_DIR}/scripts/manifest.py" attempt --id <id> --kind prop --prompt "<subject>"`.
3. **Model.** `ledger.py check` / `start --step model`, then `mcp__meshy__image_to_3d` with `image_url` = the
   picture's URL (the Meshy URL, not the local file), `ai_model meshy-smart-topology-latest`, `topology triangle`,
   `target_polycount` = budget, `texture_model meshy-n1`. Poll with `get_task`, `ledger.py done`.
4. **Size** (1 credit): `mcp__meshy__resize_model` on the model task with `resize_height` = the height and
   `origin_at bottom` (ledger step `resize`). This gives the real size with the origin on the floor, Meshy's way.
5. **Download:** `mcp__meshy__download_model` of the **resize** task (format `glb`), then
   `python "${CLAUDE_SKILL_DIR}/scripts/fetch.py" --id <id> --url <url> --name model.glb`, and the model task's
   `thumbnail_url` from `get_task` with `--name thumb.png`.
6. **Finish:** `python "${CLAUDE_SKILL_DIR}/scripts/finish_prop.py" --id <id> --model <FETCHED model.glb> --height 0.9
   --tris 4000 --collision trimesh --thumb <FETCHED thumb.png> --image-task <id> --model-task <id> --resize-task <id>
   --prompt "<subject>"`. It checks size, origin and triangles, labels the mesh for Godot's collision, checks the
   file in Godot and prints `RESULT {...}`, or a `FAILED:` / `TRY:` block that says what to do in Meshy (a model over
   budget → `remesh_model`, a wrong size → `resize_model`). A small size or origin miss it corrects itself and says
   so in `warnings`. To change collision later, run it again on the same download: no credits.
7. **Judge** (below), then `python "${CLAUDE_SKILL_DIR}/scripts/manifest.py" set-status --id <id> --status approved` (or `rejected --note "why"`).

## A character, step by step

1. **Reference picture** with `python "${CLAUDE_SKILL_DIR}/scripts/prompt.py" --kind character --subject "..."` (T-pose, front view). The image
   check adds: arms clearly apart from the body, legs apart, hands empty, nothing hanging off it (capes, long hair
   and loose cloth rig badly), big simple features.
2. `manifest.py attempt --kind character`, then `image_to_3d` with `ai_model meshy-t2.5`, `pose_mode t-pose`,
   `target_polycount` = character budget, `texture_model meshy-n1`.
3. **Rig check** (1 credit): `mcp__meshy__check_rigging`. Not riggable → read its reasons; usually a new picture.
4. **Rig** (5 credits): `mcp__meshy__rig_model` with the `animation_type` the check gave, `skeleton_template` from
   config (`mixamo`) and `height_meters` = the character's height. It adds walking and running for free.
5. **Clips.** Free ones: `download_model` of the rig task with `animation: walking` / `running`. More: find actions
   with `mcp__meshy__list_animations` (free; `rig_type` biped or quadruped), then `animate_model` (3 credits each,
   one action per clip so each clip is its own file). Nothing fits → `text_to_motion` (biped only) then `animate_model`.
   Usual set for a game character: idle, walk, run, jump; add what the game needs (attack, wave, die).
6. **Download** the rigged character (`download_model` of the rig task, `glb`) and each clip (`glb`), fetch each:
   `fetch.py --name rigged.glb`, `--name walk.glb` ...
7. **Finish:** `python "${CLAUDE_SKILL_DIR}/scripts/finish_character.py" --id <id> --model <rigged> --height 1.75 --anim idle=<idle.glb>:loop
   --anim walk=<walk.glb>:loop --anim wave=<wave.glb> --model-task .. --rig-task .. --prompt ".."`
   (`:loop` for idle, walk, run and other cycles; one-shot clips without it). Add clips later with only `--anim`.
8. **Into the game** (through the editor, like everything else; see CLAUDE.md "How to build"):
   - Make the character's own scene, `res://<where the game keeps it>/<id>.tscn`: root `CharacterBody3D` (or `Node3D`
     for scenery), the character GLB instanced as a child, a `CollisionShape3D` (capsule sized to the height), and an
     `AnimationPlayer` whose `root_node` points at the GLB instance.
   - Add each clip to the AnimationPlayer as a library named after the character (Inspector → Animation →
     Manage Animations → Load Library; with the MCP tools `node_call_method add_animation_library`). Clips are then
     played as `"<library>/<clip>"`, e.g. `jogger/walk`. Tracks use the paths of the character's own skeleton
     (`Armature/Skeleton3D:<bone>`), which match because both files come from the same rig.
   - **Root motion:** `finish_character.py` reports each clip's `travel` (how far the hips move sideways over the
     clip, in skeleton units). Near 0 = in place, which suits a CharacterBody3D moved by code. Clearly more = the clip
     walks forward by itself: either set `AnimationTree.root_motion_track` to the hips and move the body with
     `get_root_motion_position()`, or ask Meshy for an in-place action instead. Decide per game and write it in CLAUDE.md.
   - Blend clips with an `AnimationTree` (state machine or blend space) when the game needs smooth transitions.

## Judging the result

Look at it **in Godot**, not only in the thumbnail: keep a showcase scene for this (`res://showcase/models.tscn`: a
floor, a light, the models side by side and a 1.8 m reference box; not part of the game; build it through the
editor the first time). Use `game_start` + `runtime_screenshot` and show the user, from the front and the back.
Also Read Meshy's thumbnail (`.dump/meshy-asset/<id>/thumb.png`) and the `warnings` in RESULT.

Pass only if **all** hold:
- Clearly the requested thing, key parts present; matches the reference picture from the front.
- Stands upright on the floor at the right size next to the reference box and the other models.
- No blobs, holes, melted parts, floating fragments, or a floor slab fused on.
- Back side is clean: no front features copied onto it, no smeared patches.
- **Fits the style** of the other models (`style.txt`).
- Characters: limbs bend in the right places when a clip plays, no stretched or torn skin at shoulders and hips,
  hands and feet don't sink into the body, feet touch the floor in idle, loops have no visible jump.

Fail → `manifest.py set-status --status rejected --note "<why>"` and fix the cheapest way:
- wrong collision → re-run the finish script (free); wrong size → `resize_model` (1 credit), download, finish again;
- right shape, too many triangles → `remesh_model` (5 credits), then `resize_model`, download, finish again;
- right shape, wrong colours or style → `texture_model` (retexture, ~10 credits) with a new reference picture;
- wrong shape → a new reference picture (simpler, more concrete) and a new attempt;
- character won't rig or tears when moving → a new picture with arms further from the body and fewer loose parts.

## Batches

Agree ids, subjects and heights in one short message (pick sensible defaults yourself). Do all the pictures first,
show them together, then the models. Meshy runs tasks in parallel on its servers, so several models may be in
flight at once; still finish them one by one. Report a one-line verdict per model plus the total credits spent
(`python "${CLAUDE_SKILL_DIR}/scripts/ledger.py" spent --hours 12`).

## Reporting to the user

- On success: the res:// path, height, triangles, credits spent, your verdict in plain words, shown in Godot.
- On failure: the script's `FAILED:` / `TRY:` lines in plain words and what you'll do next.
- **Re-made model + open editor = stale view.** After a model's file is replaced, the open editor can show old
  textures on the new mesh until Godot is restarted; the running game is right. Say so before the user judges it.
- If the editor was open while finishing, `RESULT` says `checked_read_only: true`: the editor imports the file when
  its window is next focused. Check the import there (no errors in `editor_get_console`).

## Boundaries

- Never call the Meshy create tools outside this skill's steps (no ledger entry = lost money after a crash).
- Don't use `make-asset` (deprecated) or other generators unless the user asks by name.
- Don't hand-edit `assets/models.json` or the GLBs; re-run the scripts.
- Record new problems, workarounds and user feedback in `.dump/meshy-asset-skill/wip.md`.
