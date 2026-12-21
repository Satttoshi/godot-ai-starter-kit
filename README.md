# Godot AI starter kit

Build Godot 4 games with Claude Code agents that work through the Godot editor, the way a person would.

This repository holds the **`godot-kit` Claude Code plugin** (in `kit/`) and a starter Godot project that uses it.
The plugin brings:

- **Working rules** for agents, loaded at the start of every session: build scenes through the editor with the
  Godot MCP Toolkit tools instead of writing `.tscn` files, check every change in the
  running game, commit with Conventional Commits, release playable milestones.
- **Skills** that make content from plain words:
  - `meshy-asset`: 3D props and rigged, animated characters with [Meshy](https://www.meshy.ai) (needs a Meshy
    subscription and its MCP server), finished in Blender and checked in Godot: real size, origin on the floor,
    collision, one animation library per clip, a credit budget and a ledger of every paid call.
  - `make-vfx`: particle effects from small recipes, filmed for review.
  - `light-scene`: lighting looks (time of day, mood) photographed in the real game scene.
  - `place-object`: rests objects on the surface below them.
  - `release`: release builds, versions, changelog and tags.
  - `setup`: puts the kit into a Godot project and keeps it up to date.
  - `make-texture` (optional): tileable surface textures through a local ComfyUI.
- **A status line** showing which files the current session changed and hasn't committed (several agents can share
  one checkout).

Works on Windows and macOS.

## Requirements

- [Claude Code](https://claude.com/claude-code), Python 3.10+, Git, Node.js (for the Godot MCP bridge).
- Godot 4.7 (with its export templates for release builds).
- For `meshy-asset`: a Meshy subscription with the Meshy MCP server connected in Claude Code, and Blender.

## Use it in a game

In the game's folder (an existing Godot project, or a new folder with a `project.godot`):

```
claude plugin marketplace add Satttoshi/godot-ai-starter-kit --scope project
claude plugin install godot-kit@godot-ai-starter-kit --scope project
```

Then start Claude Code there and ask it to *set up the Godot AI kit* (the `godot-kit:setup` skill). Setup copies in
what the game needs in its own folder (the Godot MCP Toolkit addon, build and release tools, git hooks, support files
of the skills), enables the plugin for the project, finds Godot and Blender on this computer, and creates a
`CLAUDE.md` for the game if it has none. Open the project in Godot once and restart Claude Code, so the editor tools
connect.

Turn on auto-update once per computer (`/plugin` → Marketplaces → godot-ai-starter-kit → auto-update), and every
improvement to the kit reaches your games at the next session.

## Settings

| Where | What |
|---|---|
| `~/.claude/godot-kit/machine.json` | This computer's tool paths: `godot`, `blender` (and `comfy_python`, `comfy_url` for `make-texture`). |
| `<game>/.claude/game/<skill>/` | The game's own settings for a skill: art styles (`style.txt`, `style.json`), budgets, viewpoints. |

## Developing the kit

Clone this repository and register it as a local marketplace, so the plugin is read straight from `kit/`:

```
claude plugin marketplace add /path/to/godot-ai-starter-kit --scope local
claude plugin install godot-kit@godot-ai-starter-kit --scope project
```

Check changes with `claude plugin validate ./kit`. See `CLAUDE.md` for how the kit is put together.

## Credits

`addons/godot_mcp_toolkit/` is the NPGameDev Godot MCP Toolkit (MIT), vendored unchanged.
