"""Claude Code status line: what the asset pipeline is doing right now, in one line.

Shown at the bottom of every Claude terminal opened in this project (see statusLine in
.claude/settings.local.json). It reads only local files plus one quick ComfyUI ping, so it
is always current, works across sessions and uses no Claude context.
"""
from __future__ import annotations

import json
import sys
import urllib.request

RECENT_MIN = 15  # keep showing a finished job this long
Y, G, R, DIM, OFF = "\033[33m", "\033[32m", "\033[31m", "\033[2m", "\033[0m"


def comfy_state(url: str):
    """(running, pending), or None when ComfyUI isn't reachable."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/queue", timeout=0.8) as r:
            q = json.loads(r.read())
        return len(q.get("queue_running", [])), len(q.get("queue_pending", []))
    except Exception:
        return None


def main():
    try:
        sys.stdin.read()  # Claude Code sends session info as JSON; not needed here
    except Exception:
        pass
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import time

    import jobs
    import manifest as mf
    from common import load_config

    cfg = load_config()
    snap = jobs.snapshot()
    alive = [j for j in snap if j["alive"]]
    recent = [j for j in snap if not j["alive"] and time.time() - j["ended"] < RECENT_MIN * 60]
    comfy = comfy_state(cfg["comfy_url"])
    parts = []
    for j in alive:
        parts.append(f"{Y}> {jobs.describe(j)}{OFF}")
    if not alive:
        if comfy and comfy[0]:
            parts.append(f"{Y}> ComfyUI is busy with a job the pipeline didn't start (by hand or an old script){OFF}")
        else:
            parts.append(f"{G}nothing running{OFF}")
    for j in recent[-2:]:
        colour = G if j["exit"] == "0" else R
        parts.append(f"{colour}{jobs.describe(j)}{OFF}")
    try:
        assets = mf.load()["assets"]
        review = [x["id"] for x in assets if x.get("status") == "needs_review"]
        stuck = [x["id"] for x in assets if x.get("status") in ("failed", "flagged")]
        if review:
            parts.append(f"to review: {', '.join(review[:3])}{'...' if len(review) > 3 else ''}")
        if stuck:
            parts.append(f"{R}needs a decision: {', '.join(stuck[:3])}{OFF}")
    except Exception:
        pass
    if comfy is None:
        parts.append(f"{DIM}ComfyUI off{OFF}")
    print("assets | " + " | ".join(parts))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # a status line must never be noisy
        print(f"assets | status unavailable ({type(e).__name__})")
