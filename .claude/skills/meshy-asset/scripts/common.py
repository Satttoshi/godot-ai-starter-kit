"""Shared helpers for the meshy-asset scripts: config, paths, plain-language errors, Godot. Standard library only.

The Meshy generations themselves run through the Meshy MCP tools (called by Claude, not by these scripts).
These scripts handle everything around them: prompts, the credit ledger, downloads, finishing in Blender,
checking in Godot, and the asset manifest.
"""
from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
PROJECT_DIR = SKILL_DIR.parent.parent.parent  # <project>/.claude/skills/meshy-asset
ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")


class PipelineError(Exception):
    """An error with a plain explanation (what) and a suggestion (hint)."""

    def __init__(self, what: str, hint: str = ""):
        super().__init__(what)
        self.what = what
        self.hint = hint


def run_main(main):
    """Run main(); turn PipelineError into a readable FAILED/TRY block and exit code 2."""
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


def _merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        base[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return base


def load_config() -> dict:
    cfg_path = SKILL_DIR / "config.json"
    if not cfg_path.exists():
        raise PipelineError(f"Config file missing: {cfg_path}", "Restore config.json in the skill folder from git.")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    local = SKILL_DIR / "config.local.json"  # optional per-machine overrides, merged key by key
    if local.exists():
        _merge(cfg, json.loads(local.read_text(encoding="utf-8")))
    return cfg


def project_path(rel: str) -> Path:
    return (PROJECT_DIR / rel).resolve()


def work_dir(cfg: dict, asset_id: str) -> Path:
    d = project_path(cfg["work_dir"]) / asset_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def check_id(asset_id: str):
    if not ID_RE.match(asset_id):
        raise PipelineError(f"'{asset_id}' is not a valid asset id.",
                            "Use lowercase snake_case starting with a letter, e.g. wooden_stool, jogger_ghost.")


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(path)


# ---------------------------------------------------------------- Godot

EDITOR_PORT = 6550  # the MCP Toolkit editor plugin listens here while the editor has the project open


def editor_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", EDITOR_PORT), timeout=1):
            return True
    except OSError:
        return False


def run_godot(cfg: dict, args: list[str], timeout: int = 300, project: Path | None = None) -> str:
    godot = cfg["godot"]
    cmd = [godot, "--headless", "--path", str(project or PROJECT_DIR), *args]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError:
        raise PipelineError(f"Godot executable not found: {godot}",
                            "Fix 'godot' in .claude/skills/meshy-asset/config.local.json (use the _console.exe).")
    except subprocess.TimeoutExpired:
        raise PipelineError(f"Godot didn't finish within {timeout}s.", "Close any Godot window stuck on a dialog and retry.")
    return (p.stdout or "") + (p.stderr or "")
