# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

A **Godot 4.7** project (Forward Plus renderer, D3D12 on Windows, Jolt physics) that is built by AI agents through the Godot editor. Right now it is a boilerplate: the agent setup is in place and there is no game yet.

- **Design and decisions:** `.dump/game-concept/` (git-ignored, local). Once a concept exists, read it before changing how the game works.
- **Work log and working rules:** `.dump/worklog/LOG.md` and `RULES.md`.

When the game takes shape, replace this section with one paragraph on what the game is, and keep the two tables below up to date.

### Layout

| Path | What |
|---|---|
| `addons/godot_mcp_toolkit/` | Vendored MCP plugin that connects Claude Code to the editor. See "Godot MCP Toolkit". |
| `.claude/skills/` | Project skills: `meshy-asset` (3D props and rigged, animated characters via Meshy), `make-texture` (tileable surfaces), `make-vfx` (particle effects), `light-scene` (lighting looks), `place-object` (resting things on surfaces). `make-asset` is deprecated (kept for reference). |
| `.claude/scripts/session_changes.py` | Status line and hooks that track which files this session has changed and not committed. |
| `tools/` | `build.py` (export a release build) and `release.py` (version, changelog, tag). Hidden from Godot by `.gdignore`. |
| `.githooks/` | `commit-msg` (Conventional Commits) and `pre-push` (reminder about unreleased changes). |
| `vfx/` | Support files of `make-vfx`: `vfx_effect.gd` (root script of every effect), `vfx_showcase.gd` (review stage), `sprites/`. Effects land here, one folder each. |
| `world/lighting/` | Lighting recipes (`.json`) of `light-scene` and the night sky shader. Built looks land here. |
| `.dump/` | Local scratch area, git-ignored. See "Conventions". |

Folders the skills create on first use: `assets/props/`, `assets/characters/` and the manifest `assets/models.json` (`meshy-asset`), `assets/textures/` and `world/materials/` (`make-texture`).

### Things that are easy to get wrong

Add an entry here whenever something about this game costs time to find out. General ones that already apply:

- **Script-class resources.** The MCP tools can't create inline sub-resources of script classes (a custom `Resource` with `class_name`). Save them as `.tres` files and reference those.
- **Window size can't be tested in the editor.** The editor embeds the running game, and an embedded window ignores its own size and fullscreen changes. Turn off "Embed Game on Next Play" in the Game tab, or run the Godot binary with `--path .`.
- **A playtest uses the player's real files.** Anything the game writes to `user://` (saves, settings) is shared between editor runs, MCP playtests and exported builds. Once the game saves progress, back the save up before a playtest through the MCP tools and put it back afterwards, and never wipe it unless the user asked for a fresh start. Write the exact file names here when the save system exists.
- **Meshy costs money.** Every paid Meshy call goes through `meshy-asset`'s ledger (`.dump/meshy-asset/ledger.json`) with a request_id. After a crash, re-send an unfinished call with its old request_id (free) and never with a new one (pays again).
- **Skills that start a second Godot** (`make-vfx`, `light-scene`) load the game's autoloads. Their film scripts remove an autoload named `SaveSystem` so the save is never written. If the save autoload gets another name, change `film_vfx.gd` and `film_look.gd`.
- **Physics interpolation.** If it is turned on (Project Settings → Physics → Common), anything moved in `_process` needs `physics_interpolation_mode = Off`, and a teleport needs `reset_physics_interpolation()`.

## Running

The project is run from the Godot editor (and the repo is also opened in JetBrains Rider via `.idea/`). No Godot binary is on PATH; the binaries sit next to the project folder (`D:\Godot\Godot_v4.7.2-stable_win64_console.exe`):

```
godot --path . --editor        # open in editor
godot --path .                 # run the main scene
godot --path . --headless --quit   # import/validate project, surfaces script parse errors
```

There is no main scene yet. The first scene of the game should be saved as `res://main.tscn` and set as the main scene; `light-scene` expects that name (`game_scene` in its `config.json`).

### Builds

A run from the editor is a debug build. To play what a player would get, export a release build:

```
python tools/build.py          # build the working tree into D:\Godot\builds\<project folder name>\latest
python tools/build.py run      # the same, then start it
```

- **Where builds go.** `D:\Godot\builds\<project folder name>\`: `latest\` for the working tree, and one `v<version>\` per release, written by `tools/release.py`. Each folder has a `build-info.txt` with the version and commit. Builds are outside the repo.
- **It shares the real save.** A build reads and writes the same `user://` files as an editor run.
- **The game must be closed** before it can be rebuilt; the script says so if it isn't.
- **Preset and templates.** The build uses the "Windows Desktop" preset in `export_presets.cfg`. Only the Windows x64 export templates of 4.7.2 are installed (`%APPDATA%\Godot\export_templates\4.7.2.stable`); a newer Godot version needs its own.
- **Always build through the script, never with a bare `--export-release`.** A headless Godot loads the MCP plugin too, overwrites the open editor's token and removes its registry entry, and the MCP tools then fail with "no registry entry" until the plugin is turned off and on (Project Settings → Plugins) or the editor is restarted. `tools/build.py` shields both. The same goes for any other headless run of the project while the editor is open.

There is no test framework, linter, or build pipeline configured yet.

## Godot MCP Toolkit

`addons/godot_mcp_toolkit/` is the vendored **NPGameDev Godot MCP Toolkit** (MIT). Don't modify it; update it with the toolkit's own updater. It connects Claude Code to the running editor:

- **Editor side.** The plugin is enabled in `project.godot` and listens on `127.0.0.1:6550`.
- **Game side.** During playtests, the `MCPRuntimeServer` autoload listens on port 6570 and up.
- **Bridge.** Claude Code starts the bridge itself, using `npx` as set in `.mcp.json`. That file is written by the dock under Project → Tools → MCP Toolkit → Write .mcp.json.

The `mcp__godot-mcp-toolkit__*` tools only work while the project is open in the Godot editor. If they fail, ask the user to open it rather than falling back to editing files. Only some tools are listed at first; use `discover_tools` to load the others (animation, tilemap, debugger, tests and more).

## How to build: work like a human in the editor

Build the game through the editor with the MCP tools, the same way a person would in the Godot UI. Don't write `.tscn` and `.tres` files by hand, and don't build node trees from code.

- **Scenes are made of nodes.** Create scenes with `scene_create`, add child nodes with `scene_create_node`, and arrange them with `node_manage`. Then save with `editor_save_scene`.
- **Set values like the Inspector does.** Use `node_set_property` for layout, theme, text, and exported values. Put tuning values (costs, rates, speeds, multipliers) in `@export` vars so they can be edited in the Inspector, rather than hard-coding them.
- **Keep each scene small and reusable.** A button, an enemy, a pickup or a HUD row each get their own `.tscn`, and bigger scenes place copies of them. Only create nodes from code when the count truly varies at runtime, and even then create copies of a saved scene, not raw nodes.
- **Scripts add behaviour to nodes.** Attach scripts with `node_set_script`, and write them with `script_write` or `script_edit`. Check each one with `script_check`.
- **Wire up signals in the editor where possible.** Use `signal_manage` instead of calling `connect()` in `_ready()`. Use `%UniqueName` for references within a scene.
- **Global state goes in autoloads.** Things like the game state, save system and settings become autoloads, registered with `autoload_manage`.
- **Check your work in the running game.** After a change, run it with `game_start`, then look with `runtime_screenshot`, try it with `input_simulate`, and check for errors with `editor_get_console` and `debugger_get_log`.

## Skills

The skills in `.claude/skills/` generate content from plain words; each `SKILL.md` says when to use it and how to judge the result. What they need on this machine:

| Skill | Needs | Per-game settings to revisit |
|---|---|---|
| `meshy-asset` | Meshy MCP connected (paid subscription), Blender, Godot console binary | `style.txt` (the art style of every model), `spending` in `config.json` (when to ask before spending credits) |
| `make-texture` | ComfyUI running, its Python (numpy, Pillow) | `style.txt` (the art style of every surface) |
| `make-vfx` | Godot console binary | `style.json` (palette and style rules), the stage light in `film_vfx.gd` and `build_showcase.gd` |
| `light-scene` | Godot console binary | `config.json`: `game_scene` and `views` (empty until the game has a scene to photograph) |
| `place-object` | Python only | none |
| `make-asset` | **Deprecated, don't use.** Was: ComfyUI, Blender, Godot console binary | none |

- **3D models come from Meshy, through `meshy-asset`.** It wraps the `mcp__meshy__*` tools with the game's style, a credit budget and ledger, and the finishing that makes a model fit the game (size, origin, collision, animation libraries, a check in Godot). Don't call the Meshy create tools outside it. `make-asset` (local ComfyUI pipeline) is deprecated and kept only for reference; don't use it unless the user asks for it by name. `make-texture` stays in use for tileable surfaces.
- Tool paths are in each skill's `config.json`; per-machine overrides go in a `config.local.json` next to it.
- The style files still hold the look of the project this setup came from (chunky, hand-painted, matte, muted warm colours). Agree the new game's look with the user and change them **before** generating the first asset, because every later asset follows them.
- Each skill logs its problems and workarounds in `.dump/` (`<skill>-skill/wip.md`, for `make-texture` in `.dump/make-texture/wip.md`). The logs were carried over; read them when a pipeline misbehaves.
- Generated props are judged as objects in a Godot scene, not from preview images.

## Versioning

The game's version is the project setting `application/config/version` in `project.godot` (Project Settings → Application → Config → Version). It is Godot's counterpart to `version` in a `package.json`. Code reads it with `ProjectSettings.get_setting("application/config/version")`. It is `0.0.0` until the first release, which will be `0.1.0-alpha`.

- **Format.** Semantic versioning with a stage suffix while the game is unfinished: `0.1.0-alpha`, later `0.4.0-beta`, then `1.0.0`. During alpha, raise the minor number for a new playable milestone and the patch number for fixes and tuning.
- **When to release.** A version marks a playable milestone: a state of the game worth going back to (a new area, a new system, a finished balance pass, a round of fixes after a playtest). When such a milestone is finished, checked in the running game and committed, run `python tools/release.py next` without being asked, and say so in the summary. Don't release half-done work, and don't release after every commit.
- **Release.** `python tools/release.py next` (like `npm version`) works out the next version from the commits since the last tag: a `feat` or a breaking change raises the minor number, only fixes and other changelog entries raise the patch number, and commits that don't show up in the changelog are no reason for a release. It then sets the version, rebuilds `CHANGELOG.md`, commits both as `chore(release): v<version>` and tags that commit `v<version>` with the release notes as the tag message. Last, it exports a build of that version into `D:\Godot\builds\<project folder name>\v<version>\`; if that fails the release still stands, and `python tools/build.py release` redoes the build. Without an argument it only previews. Pass an explicit version for a stage change (`python tools/release.py 0.5.0-beta`).
- **Pushing.** The script does not push: `git push origin main v<version>`. The `pre-push` hook in `.githooks/` prints a reminder when there are unreleased changes; it never blocks.
- **Changelog.** `CHANGELOG.md` is generated from the commit subjects between version tags, so don't edit it by hand. `feat` lands under Added, `fix` under Fixed, `perf` and `refactor` under Changed; `docs`, `chore`, `style`, `test`, `build` and `ci` are left out. Write `feat` and `fix` subjects so a player could read them.
- **Not the save version.** If the game gets a save format version, it only changes when the save format changes, not with a release.

## Conventions

- **Conventional Commits are enforced** by `.githooks/commit-msg`. Format: `<type>[(scope)][!]: <description>` with types `feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert`. The hook is active via `git config core.hooksPath .githooks` (must be set per clone).
- **Several Claude sessions may work in this checkout at once.** The status line shows what *this* session changed and has not committed. Commit only the files that belong to your own task, and leave other uncommitted work alone.
- Line endings are normalized to LF (`.gitattributes`); files are UTF-8 (`.editorconfig`).
- `.dump/` is a git-ignored local scratch area for planning notes and dev data dumps. Every entry is a top-level folder (`.dump/<topic>/plan.md`), no loose files.
- `.godot/` is the editor cache and is git-ignored; never edit it. Commit `*.uid` and `*.import` files alongside their resources.
- `project.godot` is normally edited through the editor UI; hand edits are fine but keep its INI format intact.

## Starting another game from this boilerplate

This repository is the starting point for new games. In a copy of it:

1. Rename the folder; `tools/build.py` names the build folder and the exe after it. Set `config/name` in `project.godot` and `export_path` in `export_presets.cfg` to match.
2. `git config core.hooksPath .githooks`.
3. Create `.claude/settings.local.json` (it is not in git) with the status line and the three hooks, each calling `python "<project path>/.claude/scripts/session_changes.py"`, and `"enabledMcpjsonServers": ["godot-mcp-toolkit"]`. Copy it from this project and change the path.
4. Open the project in Godot once so the MCP plugin starts, then restart Claude Code so it connects.
5. Check the tool paths in the skills' `config.json` files, and go through "Per-game settings to revisit" above.
6. Check that the Meshy MCP is connected (`mcp__meshy__get_balance`); it is set up per user in Claude Code, not in this repo.
