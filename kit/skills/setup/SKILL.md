---
name: setup
description: Set up or update a Godot project for the Godot AI kit (godot-kit plugin), or check its state. Use when the user wants to start a new Godot game with the kit, add the kit to an existing Godot project, update a game to the kit's newer template files, set up a new computer (Windows or macOS) for the kit, or when the session start reported kit files missing or out of date, or tool paths (Godot, Blender) not set.
---

# setup: put the kit into a Godot project

The kit lives in the plugin (skills, working rules, hooks). A game only needs a few files of its own: the Godot MCP
Toolkit addon, build and release tools, git hooks, support files of the skills, and its own settings in
`.claude/game/`. `kit.py setup` puts them in and is safe to run again at any time.

## Steps

1. **Find the game folder**: the folder with `project.godot`. For a brand-new game with no Godot project yet, ask the
   user for the folder and the name, then create a minimal project there: a `project.godot` with
   `config_version=5`, `[application]` `config/name="<name>"` and
   `config/features=PackedStringArray("4.7", "Forward Plus")` (the Godot version this computer has), and
   `git init` it. Everything else comes from setup.
2. **Run setup from the game folder:**
   ```
   python "${CLAUDE_PLUGIN_ROOT}/lib/kit.py" setup
   ```
   (`python3` on macOS.) It reports every file it added, updated or kept. Pass `--godot`, `--blender` or
   `--comfy-python` when it reports a tool as MISSING and you know (or the user tells you) where it is. Typical places:
   Windows `<folder>/Godot_v4.x-stable_win64_console.exe`, `C:/Program Files/Blender Foundation/Blender x/blender.exe`;
   macOS `/Applications/Godot.app/Contents/MacOS/Godot`, `/Applications/Blender.app/Contents/MacOS/Blender`.
3. **Files the game changed itself** are kept and listed with the path of the kit's version. Show the user the
   difference in one or two sentences and ask before merging anything.
4. **Tell the user what's left**, which only they can do:
   - open the project in Godot once (the MCP Toolkit plugin starts) and restart Claude Code, so the
     `mcp__godot-mcp-toolkit__*` tools connect;
   - on a new computer, Node.js must be installed (the MCP bridge runs through `npx`), and the Meshy MCP connected
     in Claude Code for 3D models (check with `mcp__meshy__get_balance`);
   - agree the art style: `.claude/game/meshy-asset/style.txt` (and `make-vfx/style.json`) start with the kit's
     placeholder look.
5. **Commit** what setup added, as `chore: set up the Godot AI kit` (or `chore: update the Godot AI kit files`).
   `.claude/settings.local.json` and `config.local.json` files are per computer and stay out of git.

## Checking

`python "${CLAUDE_PLUGIN_ROOT}/lib/kit.py" status` lists missing or outdated kit files and unset tool paths; the
session start shows the same list when something needs attention.

## Settings in a game

| Where | What |
|---|---|
| `~/.claude/godot-kit/machine.json` | This computer: `godot`, `blender`, `comfy_python`, `comfy_url`. Applies to every game. |
| `.claude/game/<skill>/config.json` | This game's changes to a skill's defaults (merged key by key). Committed. |
| `.claude/game/<skill>/config.local.json` | This game on this computer. Not committed. |
| `.claude/game/<skill>/style.*` | This game's art style for a skill. |
| `.claude/game/kit-lock.json` | Which kit files setup installed (lets a later setup update them safely). |
