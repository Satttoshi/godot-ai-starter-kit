"""Which files has THIS Claude Code session changed and not committed yet?

Several sessions work in the same checkout on main, so `git status` alone can't say whose
changes are whose. This script keeps one small log per session and is used in two ways
(the hook comes with the kit plugin; the status line is set up per machine by `kit.py setup`):

  session_changes.py hook         PreToolUse / PostToolUse hook. Notes the files a tool changed.
  session_changes.py statusline   Status line. Prints this session's commit status, then the
                                  asset pipeline's line below it.

How a change is attributed to a session:
  * Write / Edit / NotebookEdit name their file, so that is exact.
  * Bash, PowerShell and the MCP tools (the Godot editor saves scenes itself) don't, so the
    hook photographs git's dirty files before the call and again after it; whatever became
    dirty or changed in between belongs to the call. A file another session edited in that
    window is left to that session.

A file stops counting as soon as git sees it as clean (committed or reverted).

The logs live in .git/claude-sessions/ (never tracked) and are append-only, so the hook and
the status line can't overwrite each other.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

# Set in main() from the hook's or status line's input: the plugin is installed outside the game.
ROOT = Path.cwd()
STORE = ROOT / ".git" / "claude-sessions"
ASSETS_STATUSLINE = ROOT  # the deprecated make-asset pipeline's status line, if the game still has it


def set_root(data: dict) -> bool:
    """Point ROOT at the git checkout the session works in. False when there is none (then do nothing)."""
    global ROOT, STORE, ASSETS_STATUSLINE
    start = (data.get("workspace") or {}).get("project_dir") or data.get("cwd") \
        or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    try:
        top = subprocess.run(["git", "-C", start, "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, timeout=10).stdout.strip()
    except Exception:
        return False
    if not top:
        return False
    ROOT = Path(top)
    STORE = ROOT / ".git" / "claude-sessions"
    ASSETS_STATUSLINE = ROOT / ".claude" / "skills" / "make-asset" / "scripts" / "statusline.py"
    return True
EXACT_TOOLS = {"Write", "Edit", "NotebookEdit"}
KEEP_LOG_DAYS = 14
SHOW_NAMES = 3
Y, G, DIM, OFF = "\033[33m", "\033[32m", "\033[2m", "\033[0m"


def key(path: str) -> str:
    return path.casefold() if sys.platform == "win32" else path


def rel(path: str):
    """Repo-relative path with forward slashes, or None when it is outside the repo."""
    try:
        r = os.path.relpath(os.path.realpath(path), os.path.realpath(ROOT))
    except ValueError:  # other drive
        return None
    return None if r.startswith("..") else r.replace("\\", "/")


def git_dirty() -> dict:
    """{key: (path, fingerprint)} for every file git sees as changed or untracked."""
    out = subprocess.run(
        ["git", "-C", str(ROOT), "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        capture_output=True, timeout=20,
    ).stdout.decode("utf-8", errors="replace")
    dirty = {}
    entries = out.split("\0")
    i = 0
    while i < len(entries):
        e = entries[i]
        i += 1
        if len(e) < 4:
            continue
        status, path = e[:2], e[3:]
        if "R" in status or "C" in status:
            i += 1  # the old name follows as its own entry
        try:
            st = os.stat(ROOT / path)
            fp = [status, st.st_mtime_ns, st.st_size]
        except OSError:
            fp = [status, None, None]
        dirty[key(path)] = (path, fp)
    return dirty


def log_path(session: str) -> Path:
    return STORE / f"{session}.jsonl"


def append(session: str, record: dict):
    STORE.mkdir(exist_ok=True)
    with open(log_path(session), "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def read_log(path: Path) -> list:
    records = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                records.append(json.loads(line))
            except ValueError:
                pass  # a half-written line
    except OSError:
        pass
    return records


def open_paths(records: list) -> dict:
    """{key: path} of the files touched and not seen clean since."""
    touched, cleaned = {}, {}
    for r in records:
        for p in r.get("touch", []):
            touched[key(p)] = (r["t"], p)
        for p in r.get("clean", []):
            cleaned[key(p)] = r["t"]
    return {k: p for k, (t, p) in touched.items() if t > cleaned.get(k, 0)}


def tidy():
    now = time.time()
    for f in STORE.iterdir():
        limit = 1 if f.name.startswith("pre-") else KEEP_LOG_DAYS
        try:
            if now - f.stat().st_mtime > limit * 86400:
                f.unlink()
        except OSError:
            pass


def edited_elsewhere(session: str, since: float) -> set:
    """Files other sessions changed with Write/Edit since `since`."""
    keys = set()
    for f in STORE.glob("*.jsonl"):
        if f.stem == session:
            continue
        for r in read_log(f):
            if r.get("src") == "edit" and r["t"] >= since:
                keys.update(key(p) for p in r.get("touch", []))
    return keys


def hook(data: dict):
    session = data.get("session_id")
    if not session:
        return
    event = data.get("hook_event_name", "")
    tool = data.get("tool_name", "")
    if tool in EXACT_TOOLS:
        if event == "PostToolUse":
            inp = data.get("tool_input") or {}
            path = rel(inp.get("file_path") or inp.get("notebook_path") or "")
            if path:
                append(session, {"t": time.time(), "src": "edit", "touch": [path]})
        return
    pre_file = STORE / f"pre-{session}-{data.get('tool_use_id') or 'x'}.json"
    if event == "PreToolUse":
        STORE.mkdir(exist_ok=True)
        snap = {k: fp for k, (_, fp) in git_dirty().items()}
        pre_file.write_text(json.dumps({"t": time.time(), "dirty": snap}), encoding="utf-8")
        tidy()
        return
    try:  # PostToolUse or PostToolUseFailure
        pre = json.loads(pre_file.read_text(encoding="utf-8"))
        pre_file.unlink()
    except (OSError, ValueError):
        return
    changed = {k: p for k, (p, fp) in git_dirty().items() if pre["dirty"].get(k) != fp}
    if changed:
        theirs = edited_elsewhere(session, pre["t"] - 1)
        mine = sorted(p for k, p in changed.items() if k not in theirs)
        if mine:
            append(session, {"t": time.time(), "src": "snapshot", "touch": mine})


def commit_status(session: str) -> str:
    read_at = time.time()
    records = read_log(log_path(session))  # read before asking git, so git is never behind the log
    if not any(r.get("touch") for r in records):
        return f"{DIM}git | no changes from this session{OFF}"
    mine = open_paths(records)
    dirty = git_dirty()
    clean = [p for k, p in mine.items() if k not in dirty]
    if clean:
        append(session, {"t": read_at, "clean": clean})
    left = sorted(p for k, p in mine.items() if k in dirty)
    if not left:
        return f"{G}git | all committed{OFF}"
    names = ", ".join(p.rsplit("/", 1)[-1] for p in left[:SHOW_NAMES])
    more = f", +{len(left) - SHOW_NAMES}" if len(left) > SHOW_NAMES else ""
    files = "1 file" if len(left) == 1 else f"{len(left)} files"
    return f"{Y}git | UNCOMMITTED CHANGES: {files} ({names}{more}){OFF}"


def statusline(raw: bytes, data: dict):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        print(commit_status(data["session_id"]))
    except Exception as e:  # a status line must never be noisy
        print(f"git | status unavailable ({type(e).__name__})")
    if ASSETS_STATUSLINE.exists():
        try:
            out = subprocess.run([sys.executable, str(ASSETS_STATUSLINE)], input=raw,
                                 capture_output=True, timeout=8).stdout
            print(out.decode("utf-8", errors="replace").rstrip())
        except Exception:
            pass


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    raw = sys.stdin.buffer.read()
    try:
        data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
    except ValueError:
        data = {}
    if not set_root(data):
        if mode == "statusline":
            print("git | not a git checkout")
        return
    if mode == "statusline":
        statusline(raw, data)
    elif mode == "hook":
        try:
            hook(data)
        except Exception:
            pass  # never get in the way of a tool call


if __name__ == "__main__":
    main()
