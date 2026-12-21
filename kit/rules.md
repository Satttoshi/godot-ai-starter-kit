# Godot AI kit: working rules

This is a Godot 4 game built by AI agents through the Godot editor, with the `godot-kit` plugin. These rules come from
the plugin and apply to every game that uses it. The game's own `CLAUDE.md` says what this game is, its layout, and
its own traps; where the two differ, the game's `CLAUDE.md` wins.

## How to build: work like a human in the editor

Build the game through the editor with the Godot MCP tools (`mcp__godot-mcp-toolkit__*`), the same way a person would
in the Godot UI. Don't write `.tscn` and `.tres` files by hand, and don't build node trees from code.

- **Scenes are made of nodes.** Create scenes with `scene_create`, add child nodes with `scene_create_node`, and arrange
  them with `node_manage`. Then save with `editor_save_scene`.
- **Set values like the Inspector does.** Use `node_set_property` for layout, theme, text, and exported values. Put
  tuning values (costs, rates, speeds, multipliers) in `@export` vars so they can be edited in the Inspector, rather
  than hard-coding them.
- **Keep each scene small and reusable.** A button, an enemy, a pickup or a HUD row each get their own `.tscn`, and
  bigger scenes place copies of them. Only create nodes from code when the count truly varies at runtime, and even
  then create copies of a saved scene, not raw nodes.
- **Scripts add behaviour to nodes.** Attach scripts with `node_set_script`, and write them with `script_write` or
  `script_edit`. Check each one with `script_check`.
- **Wire up signals in the editor where possible.** Use `signal_manage` instead of calling `connect()` in `_ready()`.
  Use `%UniqueName` for references within a scene.
- **Global state goes in autoloads.** Things like the game state, save system and settings become autoloads,
  registered with `autoload_manage`.
- **Check your work in the running game.** After a change, run it with `game_start`, then look with
  `runtime_screenshot`, try it with `input_simulate`, and check for errors with `editor_get_console` and
  `debugger_get_log`.

## The Godot MCP Toolkit

`addons/godot_mcp_toolkit/` is the vendored **NPGameDev Godot MCP Toolkit** (MIT). Don't modify it; update it with the
toolkit's own updater. The editor plugin listens on `127.0.0.1:6550`; during playtests the `MCPRuntimeServer` autoload
listens on port 6570 and up; Claude Code starts the bridge from `.mcp.json`.

The MCP tools only work while the project is open in the Godot editor. If they fail, ask the user to open it rather
than falling back to editing files. Only some tools are listed at first; use `discover_tools` to load the others
(animation, tilemap, debugger, tests and more).

## Things that are easy to get wrong (in every game)

- **Script-class resources.** The MCP tools can't create inline sub-resources of script classes (a custom `Resource`
  with `class_name`). Save them as `.tres` files and reference those.
- **Window size can't be tested in the editor.** The editor embeds the running game, and an embedded window ignores
  its own size and fullscreen changes. Turn off "Embed Game on Next Play" in the Game tab, or run Godot with `--path .`.
- **A playtest uses the player's real files.** Anything the game writes to `user://` (saves, settings) is shared between
  editor runs, MCP playtests and exported builds. Once the game saves progress, back the save up before a playtest
  through the MCP tools and put it back afterwards, and never wipe it unless the user asked for a fresh start. The
  game's `CLAUDE.md` names the save files.
- **A second Godot next to the open editor.** A headless Godot run of the project loads the MCP plugin too, overwrites
  the open editor's token and removes its registry entry; the MCP tools then fail with "no registry entry" until the
  plugin is turned off and on (Project Settings → Plugins) or the editor is restarted. Export only through
  `tools/build.py`, which shields this. The kit's skills avoid it on their own.
- **Skills that start a second Godot** (`make-vfx`, `light-scene`) load the game's autoloads. Their film scripts remove
  an autoload named `SaveSystem` so the save is never written. Name the save autoload `SaveSystem`.
- **Physics interpolation.** If it is turned on (Project Settings → Physics → Common), anything moved in `_process`
  needs `physics_interpolation_mode = Off`, and a teleport needs `reset_physics_interpolation()`.
- **Meshy costs money.** Every paid Meshy call goes through `meshy-asset`'s ledger with a request_id. After a crash,
  re-send an unfinished call with its old request_id (free), never with a new one (pays again).

## Skills of the kit

They make content from plain words; each `SKILL.md` says when to use it and how to judge the result.

| Skill | Needs on this computer | Per-game settings (in `.claude/game/<skill>/`) |
|---|---|---|
| `meshy-asset` | Meshy MCP (paid subscription), Blender, Godot | `style.txt` (art style of every model), `config.json` → `spending` |
| `make-vfx` | Godot | `style.json` (palette and style rules) |
| `light-scene` | Godot | `config.json`: `game_scene`, `views` |
| `place-object` | Python only | none |
| `make-texture` | optional: a local ComfyUI and its Python (numpy, Pillow) | `style.txt` (art style of every surface) |

Also: `setup` (put the kit into a game, update it, set up a computer) and `release` (builds, versions, changelog).

- **Settings are layered.** The kit's defaults, then `~/.claude/godot-kit/machine.json` (tool paths of this computer:
  `godot`, `blender`, `comfy_python` ...), then `.claude/game/<skill>/config.json` (this game, committed), then
  `config.local.json` next to it (this game on this computer, git-ignored). Change a game's settings in
  `.claude/game/`, never in the plugin folder (it is replaced on every update).
- **Agree the art style with the user before the first asset.** The style files start with the kit's placeholder look
  (chunky, hand-painted, matte, muted warm colours); every later asset follows them.
- **3D models come from Meshy, through `meshy-asset`.** Don't call the Meshy create tools outside it. A deprecated
  `make-asset` skill (local ComfyUI pipeline) may still exist in older games; don't use it unless the user asks.
- **Run skill scripts from the game folder** (they find the game from the current directory). Each skill's logs of
  problems and workarounds go to `.dump/<skill>-skill/wip.md`; read them when a pipeline misbehaves.
- Generated models and effects are judged in a Godot scene, not from preview images.

## Builds and versions

Release builds come from `python tools/build.py`, versions and the changelog from `python tools/release.py`. The version
is `application/config/version` in `project.godot` (`0.1.0-alpha` first). When a playable milestone is finished, checked
in the running game and committed, release it without being asked. The `release` skill has the details: use it
before building, versioning or releasing, and to write `feat`/`fix` commit subjects so a player could read them.

## Conventions

- **Conventional Commits are enforced** by `.githooks/commit-msg`: `<type>[(scope)][!]: <description>` with types
  `feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert` (active through `git config core.hooksPath .githooks`,
  which kit setup sets).
- **Several Claude sessions may work in this checkout at once.** The status line shows what *this* session changed
  and has not committed. Commit only the files that belong to your own task, and leave other uncommitted work alone.
- Line endings are LF (`.gitattributes`); files are UTF-8 (`.editorconfig`).
- `.dump/` is a git-ignored local scratch area for plans, logs and data dumps; every entry is a top-level folder
  (`.dump/<topic>/plan.md`), no loose files. Design and decisions live in `.dump/game-concept/`, the work log and
  working rules of long unattended work in `.dump/worklog/LOG.md` and `RULES.md`.
- `.godot/` is the editor cache and git-ignored; never edit it. Commit `*.uid` and `*.import` files with their resources.
- `project.godot` is normally edited through the editor UI; hand edits are fine but keep its INI format intact.
- The first scene of a game is `res://main.tscn`, set as the main scene (`light-scene` expects that name).
