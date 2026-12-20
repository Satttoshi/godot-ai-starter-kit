---
name: place-object
description: Place, stack, move or arrange any 3D object in a Godot scene (props, furniture, machines, characters, pickups, whole wrapper scenes) so it actually rests on the surface under it (floor, table, shelf, another object). Use whenever something is put on, onto, on top of or next to something else, when dressing or furnishing a room or level, or when the user says something is floating, hovering, sunk in or clipping. Not needed for lights, cameras, areas and other nodes that don't rest on a surface.
---

# place-object: things that really sit on things

**Rule: never take a resting height from a bounding box.** Bounding boxes (`scene_spatial_map`) are fine
for rough layout, spacing and finding free space. They are wrong for the height of anything stacked:
a barrel's box ends at its rim, but a pot stands on the lid 2.4 cm lower. The height always comes from
`drop_onto.py`, which measures the real meshes.

## Steps for every placed object

1. **Rough position** in the editor (MCP tools): pick X/Z, set any rotation or scale on the object first,
   because the result depends on them.
2. **Save the scene** (`editor_save_scene`). The script reads the `.tscn` from disk.
3. **Measure:**
   ```
   python .claude/skills/place-object/scripts/drop_onto.py --scene <scene.tscn> --object <node path> --support <node path>
   ```
   - `--at=X,Z`: world spot for the object's origin. Write it with `=` so negative numbers work.
     Default: the centre of the support.
   - `--surface-y Y` instead of `--support`: for a flat surface with no imported model, such as the
     floor or a box-mesh tabletop. Here the bounding-box top from `scene_spatial_map` is exact, so use it.
     The object keeps its current X/Z unless `--at` is given.
   - `--below Y`: ignore support geometry above Y, to land on a lower shelf instead of the top one.
   - Node paths are as in the scene tree (`Props/mug`), relative to the scene root.
4. **Apply** the printed `global_position` to the object with `node_set_property`, then save.
5. **Look at it.** Take `editor_screenshot` with `node_path` set to the object (tool group `editor_advanced`,
   load with `discover_tools`). The view it gives is fairly wide: it catches gross mistakes (wrong
   support, far off-centre, sunk in, clearly floating), not a gap of a centimetre or two. The script's
   numbers are the proof of contact; the screenshot is the sanity check. Report it that way, and don't
   claim to have seen a tight fit that the picture can't show.

## Reading the result

`RESULT {...}` has `global_position` (what to set), `moved_by`, `support_height_under_base` and `warnings`.
Act on every warning; don't apply a position that has one without a reason:

| Warning | Meaning | Do |
|---|---|---|
| base hangs over the edge | Part of the base has nothing under it. | Move it inward with `--at`. |
| base isn't flat on the surface | It is perched on a rim, a bump or a slope, with air under part of it. | Move to a flat part, or accept if it should lean there. |
| middle is not over its contact area | It would tip over in real life. | Move it, or pick a different support. |

`FAILED:` / `TRY:` lines explain problems in plain words (node not found, object not above the support).

## Limits

- The object is lowered straight down. It is not tilted to settle on a slope and it doesn't slide.
- Only imported models (`.glb`, also inside instanced `.tscn` wrapper scenes) are measured. Primitive
  meshes and CSG shapes are invisible to the script: use `--surface-y` for those.
- Only resting on top of something is covered. Wall-mounted and ceiling-hung objects are not: the
  script has no sideways or upward direction yet.
- Unsaved editor changes are not seen. Save first.
- Stacks: place from the bottom up, saving after each object, so each one lands on the final spot of the one below.
