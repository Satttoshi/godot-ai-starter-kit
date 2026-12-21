# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

The general working rules (building through the editor with the MCP tools, the kit's skills, builds, versions and
commits) come from the **godot-kit** plugin and are loaded at the start of every session. This file only holds what
is specific to this game; where it differs from the kit's rules, this file wins.

## Project

**{{NAME}}**, a Godot 4 game. No concept yet.

- **Design and decisions:** `.dump/game-concept/` (git-ignored, local). Once a concept exists, read it before changing
  how the game works.

When the game takes shape, replace this section with one paragraph on what the game is, and keep the sections below
up to date.

## Layout

| Path | What |
|---|---|
| `addons/godot_mcp_toolkit/` | Vendored Godot MCP Toolkit (connects Claude Code to the editor). Don't modify it. |
| `.claude/game/` | This game's settings for the kit's skills (art styles, budgets, viewpoints). |
| `tools/`, `.githooks/` | Build and release scripts, commit hooks (from the kit; `kit.py setup` updates them). |
| `vfx/` | Effects of `make-vfx`, one folder each, plus its support files. |
| `world/lighting/` | Lighting looks of `light-scene` and the night sky shader. |

## Running

The project is run from the Godot editor. The Godot binary of each computer is in `~/.claude/godot-kit/machine.json`.

## Things that are easy to get wrong

Add an entry here whenever something about this game costs time to find out.

- **The save.** When the game saves progress, write the exact `user://` file names here, and back them up before a
  playtest (see the kit's rules).
