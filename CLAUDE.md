# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

**godot-ai-starter-kit** (public, github.com/Satttoshi/godot-ai-starter-kit) is two things in one repo:

1. **The `godot-kit` Claude Code plugin** in `kit/`, and the marketplace that publishes it
   (`.claude-plugin/marketplace.json`, marketplace `godot-ai-starter-kit`). Every game made with this setup gets its
   working rules, skills and hooks from this plugin, so they are maintained here, once. It must work on Windows and
   macOS.
2. **A starter Godot 4.7 project** at the root (Forward Plus, Jolt physics), with the kit set up the same way as in
   any game. There is no game in it. Use it to try changes to the kit in a real project.

The kit's working rules (`kit/rules.md`) are loaded into every session by the plugin's SessionStart hook, also here;
they describe how games are built. This file adds what is specific to maintaining the kit.

## Layout

| Path | What |
|---|---|
| `kit/.claude-plugin/plugin.json` | The plugin manifest. No `version` on purpose: every commit is a new version, so a push reaches every computer with auto-update on. |
| `kit/rules.md` | Always-on working rules for games. Printed at session start by `kit/lib/kit.py session-start`; keep the whole output under 10,000 characters (it is cut off above that). Details belong in a skill. |
| `kit/CLAUDE.template.md` | The CLAUDE.md a new game starts with. |
| `kit/lib/gamekit.py` | Shared by every skill script: finds the game (env `GAME_PROJECT_DIR`, `CLAUDE_PROJECT_DIR`, else the nearest `project.godot` above the current directory) and layers the settings. |
| `kit/lib/kit.py` | `setup` / `status` / `machine` / `session-start`. Setup copies `kit/template/` into a game and records it in `.claude/game/kit-lock.json`. |
| `kit/template/` | Files a game needs in its own folder: `tools/`, `.githooks/`, skill support files in `vfx/` and `world/lighting/`, `export_presets.cfg` (`{{NAME}}` is replaced), `.gitattributes`, `.editorconfig`, the `.gitignore` lines. |
| `kit/skills/` | `setup`, `release`, `meshy-asset`, `make-vfx`, `light-scene`, `place-object`, `make-texture` (optional, needs a local ComfyUI). |
| `kit/hooks/hooks.json`, `kit/scripts/session_changes.py` | SessionStart rules, and the hooks behind the "uncommitted changes of this session" status line. |
| `.claude/skills/make-asset/` | The deprecated local ComfyUI prop pipeline. Kept for reference, not part of the kit; don't use it. |
| `addons/godot_mcp_toolkit/` | Vendored NPGameDev Godot MCP Toolkit (MIT). Setup copies it into games from this repo. Don't modify it. |
| Root `tools/`, `.githooks/`, `vfx/`, `world/lighting/`, `.claude/game/` | This starter project's installed copies from `kit/template/`. |

## Rules for changing the kit

- **Change `kit/`, not the installed copies.** The template files at the root are copies; edit `kit/template/` and run
  `python kit/lib/kit.py setup` to bring them in (it updates copies that weren't changed by hand).
- **Paths.** Skill scripts never assume they are inside the game: use `gamekit.project_dir()`,
  `gamekit.load_config(skill)` and `gamekit.skill_file(skill, name)`. In a SKILL.md, refer to the skill's files with
  `${CLAUDE_SKILL_DIR}` and to the plugin with `${CLAUDE_PLUGIN_ROOT}` (Claude Code fills them in; they are not set in
  the Bash tool's environment).
- **Settings.** Defaults in `kit/skills/<skill>/config.json`; per computer in `~/.claude/godot-kit/machine.json`;
  per game in `<game>/.claude/game/<skill>/config.json` (+ `config.local.json`). Never put a personal path in a
  default: this repo is public.
- **Windows and macOS.** Hook commands run `python ... || python3 ...`, so a hook script must always exit 0 (or it
  runs twice). Use `pathlib`, no shell-specific syntax in scripts, and check tool paths per OS (`find_tool` in
  `kit.py`). The build script picks the "Windows Desktop" or "macOS" preset. The macOS paths are written from the
  docs and have not been run on a Mac yet; fix them there when they fail.
- **Don't break games on update.** Every game gets every push. Keep settings keys, file locations and script
  arguments backward compatible, or make setup migrate them.
- **Check before committing:** `claude plugin validate ./kit` and `claude plugin validate .`, then a fresh session in
  this repo (the session start should show the rules and the `godot-kit:` skills).
- **Never run a headless Godot on a project with the MCP addon while an editor is open** (it breaks the editor's MCP
  connection); `tools/build.py` and the skills shield this, ad-hoc test commands don't.

## Developing the kit

Claude Code registers a marketplace once per user, by name, with one source: on every computer
`godot-ai-starter-kit` points at GitHub, also here. So this repo's own sessions, like every game's, run the
**pushed** kit, not the working tree.

- **Try a change before pushing:** start Claude Code with `claude --plugin-dir <this repo>/kit` in a scratch Godot
  project that doesn't have the plugin enabled (otherwise its skills load twice). Scripts can also be run directly:
  `python kit/lib/kit.py setup --project <scratch game>`, `python kit/skills/<skill>/scripts/... ` from inside it.
- **Release a change:** commit and push. Computers with auto-update get it in their next session;
  `claude plugin marketplace update godot-ai-starter-kit` then `claude plugin update godot-kit@godot-ai-starter-kit
  --scope project` gets it at once (a running session needs `/reload-plugins` or a restart).
- Don't register this checkout as a `directory` marketplace: it would replace the GitHub source for every game on
  the computer, and half-finished edits would reach them all.

## Versioning of this repo

Conventional Commits (enforced by `.githooks/commit-msg`). Kit changes are `feat(kit)`, `fix(kit)`,
`refactor(kit)` or `docs(kit)`; the plugin has no version number of its own (see above). The starter project's
`application/config/version` stays `0.0.0`.
