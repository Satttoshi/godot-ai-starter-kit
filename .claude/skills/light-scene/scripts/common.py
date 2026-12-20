"""Shared helpers for the light-scene pipeline: paths, config, plain-language errors
and running Godot. Standard library only."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
PROJECT_DIR = SKILL_DIR.parent.parent.parent  # <project>/.claude/skills/light-scene


class PipelineError(Exception):
    """An error with a plain explanation (what) and a suggestion (hint)."""

    def __init__(self, what: str, hint: str = ""):
        super().__init__(what)
        self.what = what
        self.hint = hint


def run_main(main):
    """Run main(); turn PipelineError into a readable message and exit code 2."""
    try:
        sys.exit(main() or 0)
    except PipelineError as e:
        print("\n" + "=" * 70, flush=True)
        print("FAILED: " + e.what)
        if e.hint:
            print("TRY:    " + e.hint)
        print("=" * 70, flush=True)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\nStopped by user.")
        sys.exit(130)


def log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def read_json(path: Path, what: str) -> dict:
    if not path.exists():
        raise PipelineError(f"{what} is missing: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise PipelineError(f"{what} is not valid JSON ({path}): {e}",
                            "Fix the syntax; a trailing comma or a missing quote is the usual cause.")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def load_config() -> dict:
    cfg = read_json(SKILL_DIR / "config.json", "The skill's config.json")
    local = SKILL_DIR / "config.local.json"  # optional per-machine overrides
    if local.exists():
        cfg.update(read_json(local, "config.local.json"))
    return cfg


def res_path(path: Path) -> str:
    return "res://" + path.resolve().relative_to(PROJECT_DIR).as_posix()


def run_godot(cfg: dict, script: str, args: list[str], *, window: bool = False,
              extra: list[str] | None = None, timeout: int = 120) -> str:
    """Run one of the skill's Godot scripts inside the project and return its output.
    `window` opens a small real window, which rendering needs; otherwise headless."""
    cmd = [cfg["godot"], "--path", str(PROJECT_DIR)]
    if not window:
        cmd.append("--headless")
    cmd += [*(extra or []), "--script", str(SCRIPTS_DIR / script), "--", *args]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
    except FileNotFoundError:
        raise PipelineError(f"Godot executable not found: {cfg['godot']}",
                            "Fix the 'godot' path in .claude/skills/light-scene/config.json (use the _console.exe).")
    except subprocess.TimeoutExpired:
        raise PipelineError(f"Godot didn't finish within {timeout} s.",
                            "Close any Godot window that is stuck (not the editor) and run the command again.")
    return (p.stdout or "") + (p.stderr or "")


def godot_problems(out: str) -> list[str]:
    """Error lines from Godot's output, without the noise other autoloads print."""
    return [l.strip() for l in out.splitlines()
            if l.startswith(("ERROR", "SCRIPT ERROR", "WARNING")) or "Parse Error" in l]
