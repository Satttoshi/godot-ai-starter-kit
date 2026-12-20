"""Registry of detached jobs, so any terminal can see what is running right now.

run_detached.py writes one small file per job into <work_dir>/.jobs/. status.py and
statusline.py read them, check whether the process is still alive and pick the last
STAGE line out of its log. Nothing here talks to ComfyUI or costs GPU time.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from common import load_config, pid_alive, project_path

KEEP_FINISHED_S = 24 * 3600  # forget finished jobs after a day
STAGE_RE = re.compile(r"^STAGE (\S+) (.*?)(?: @(\d\d):(\d\d))?$")


def jobs_dir() -> Path:
    return project_path(load_config()["work_dir"]) / ".jobs"


def register(pid: int, script: str, args: list[str], log: Path):
    """Called by run_detached.py right after it starts a job."""
    asset_id = args[args.index("--id") + 1] if "--id" in args[:-1] else ""
    d = jobs_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{pid}.json").write_text(json.dumps(
        {"pid": pid, "id": asset_id, "script": Path(script).name, "args": args, "log": str(log),
         "started": time.time()}, indent=1), encoding="utf-8")


def _tail(path: Path, size=65536) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - size))
            return f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


def snapshot() -> list[dict]:
    """All known jobs, oldest first. Each has: label, alive, minutes, stage, stage_minutes, exit, ended."""
    out = []
    d = jobs_dir()
    if not d.exists():
        return out
    now = time.time()
    for f in d.glob("*.json"):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        log = Path(j.get("log", ""))
        lines = _tail(log)
        j["label"] = j.get("id") or Path(j.get("script", "job")).stem
        j["exit"] = next((l.split()[1] for l in reversed(lines) if l.startswith("PIPELINE_EXIT ") and len(l.split()) > 1), None)
        j["alive"] = j["exit"] is None and pid_alive(int(j.get("pid", 0)))
        j["stage"], j["stage_minutes"] = "", None
        for l in reversed(lines):
            m = STAGE_RE.match(l)
            if m:
                j["stage"] = m.group(2).strip()
                if m.group(3):
                    lt = time.localtime(now)
                    j["stage_minutes"] = (lt.tm_hour * 60 + lt.tm_min - int(m.group(3)) * 60 - int(m.group(4))) % 1440
                break
        try:
            j["ended"] = None if j["alive"] else log.stat().st_mtime
        except OSError:
            j["ended"] = None if j["alive"] else j.get("started", now)
        j["minutes"] = int(((now if j["alive"] else j["ended"]) - j.get("started", now)) / 60)
        if not j["alive"] and now - j["ended"] > KEEP_FINISHED_S:
            try:
                f.unlink()
            except OSError:
                pass
            continue
        out.append(j)
    return sorted(out, key=lambda j: j.get("started", 0))


def describe(j: dict) -> str:
    """One plain line for a job, e.g. 'couch: 2/4 3d-model about 10-20 min (7 min in this step)'."""
    if j["alive"]:
        if j["stage"].startswith("queued"):
            return f"{j['label']}: waiting in line ({j['stage']})"
        if j["stage"]:
            mins = j["stage_minutes"] if j["stage_minutes"] is not None else j["minutes"]
            return f"{j['label']}: {j['stage']} ({mins} min in this step, {j['minutes']} min total)"
        return f"{j['label']}: {j['script']} running ({j['minutes']} min so far)"
    ago = int((time.time() - j["ended"]) / 60)
    if j["exit"] == "0":
        how = "image ready to check" if j["stage"] == "image-ready" else "finished OK"
    elif j["exit"] is None:
        how = "stopped without finishing (crashed or was killed)"
    else:
        how = "FAILED"
    return f"{j['label']}: {how} {ago} min ago"
