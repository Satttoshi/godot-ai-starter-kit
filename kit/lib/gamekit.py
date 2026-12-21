"""Shared by every skill of the Godot AI kit: where the game is, and the settings that apply to it.

The skills live in the plugin, not in the game, so they find the game from the outside:
  1. the GAME_PROJECT_DIR environment variable, if set;
  2. else CLAUDE_PROJECT_DIR (set for hooks);
  3. else the nearest folder at or above the current directory that holds project.godot.

Settings are layered, later wins (dicts merge key by key):
  1. <plugin>/skills/<skill>/config.json            defaults, shipped with the plugin
  2. ~/.claude/godot-kit/machine.json                this computer: tool paths for every skill and game
                                                     ("godot", "blender", "comfy_url", "comfy_python", ...),
                                                     plus optional per-skill sections {"<skill>": {...}}
  3. <game>/.claude/game/<skill>/config.json         this game (committed)
  4. <game>/.claude/game/<skill>/config.local.json   this game on this computer (git-ignored)

Other per-game files (style.txt, style.json ...) are looked up in <game>/.claude/game/<skill>/ first and fall
back to the plugin's copy: see skill_file(). Standard library only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent          # <plugin>
SKILLS_DIR = KIT_ROOT / "skills"
MACHINE_DIR = Path.home() / ".claude" / "godot-kit"
MACHINE_FILE = MACHINE_DIR / "machine.json"
GAME_DIR_NAME = Path(".claude") / "game"


class NoProject(Exception):
    pass


def find_project(start: Path | None = None) -> Path:
    for var in ("GAME_PROJECT_DIR", "CLAUDE_PROJECT_DIR"):
        v = os.environ.get(var)
        if v and (Path(v) / "project.godot").exists():
            return Path(v).resolve()
    here = (start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        if (d / "project.godot").exists():
            return d
    raise NoProject(
        f"No Godot project found at or above {here}. Run the command from inside the game's folder "
        "(the one with project.godot), or set GAME_PROJECT_DIR to it.")


def project_dir() -> Path:
    """The game folder, or exit with a plain message (scripts call this at import time)."""
    try:
        return find_project()
    except NoProject as e:
        print("\n" + "=" * 70 + "\nFAILED: " + str(e) + "\n" + "=" * 70, flush=True)
        raise SystemExit(2)


def merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        if k.startswith("_"):
            continue
        base[k] = merge(dict(base[k]), v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return base


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        print(f"\nFAILED: {path} is not valid JSON ({e}).\nTRY:    Fix the syntax (a trailing comma or a missing "
              "quote is the usual cause).", flush=True)
        raise SystemExit(2)


def machine() -> dict:
    return _read(MACHINE_FILE)


def game_skill_dir(skill: str, project: Path | None = None) -> Path:
    return (project or project_dir()) / GAME_DIR_NAME / skill


def load_config(skill: str, project: Path | None = None) -> dict:
    cfg = _read(SKILLS_DIR / skill / "config.json")
    m = machine()
    tools = {k: v for k, v in m.items() if not isinstance(v, dict)}
    merge(cfg, {k: v for k, v in tools.items() if k in cfg})   # tool paths only where the skill uses them
    merge(cfg, m.get(skill, {}))
    g = game_skill_dir(skill, project)
    merge(cfg, _read(g / "config.json"))
    merge(cfg, _read(g / "config.local.json"))
    return cfg


def skill_file(skill: str, name: str, project: Path | None = None) -> Path:
    """A per-game file: the game's own copy if it has one, else the plugin's default."""
    own = game_skill_dir(skill, project) / name
    return own if own.exists() else SKILLS_DIR / skill / name


def where_config(skill: str) -> str:
    """Plain words for error hints: where to change a setting."""
    return (f"{MACHINE_FILE} for tool paths on this computer, or .claude/game/{skill}/config.json in the game "
            f"(see 'Settings' in the kit's README)")
