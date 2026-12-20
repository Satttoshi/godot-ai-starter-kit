"""Compact status of all props: one line each, plus what ComfyUI is doing. Cheap to run often.

    python status.py            # all assets
    python status.py --active   # only assets not approved yet
"""
from __future__ import annotations

import argparse
import re
import time

import jobs
import manifest as mf
from common import Comfy, PipelineError, load_config, project_path, run_main


def last_stage(log_path) -> str:
    if not log_path.exists():
        return ""
    lines = [l for l in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
             if l.startswith(("STAGE", "PIPELINE_EXIT", "FAILED:"))]
    if not lines:
        return ""
    l = lines[-1]
    if l.startswith("STAGE"):
        return re.sub(r"^STAGE \S+ ", "", l)
    return l


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--active", action="store_true")
    a = ap.parse_args()
    cfg = load_config()
    work = project_path(cfg["work_dir"])
    snap = jobs.snapshot()
    running = [j for j in snap if j["alive"]]
    print("RUNNING NOW: " + ("nothing" if not running else ""))
    for j in running:
        print("  " + jobs.describe(j))
    recent = [j for j in snap if not j["alive"] and time.time() - j["ended"] < 3600]
    if recent:
        print("FINISHED IN THE LAST HOUR:")
        for j in recent:
            print("  " + jobs.describe(j))
    print("PROPS:")
    for x in mf.load()["assets"]:
        if a.active and x["status"] == "approved":
            continue
        print(f"{x['id']:<22} {x['status']:<13} try {x.get('attempts') or 0}/{cfg['max_attempts']}  "
              f"{last_stage(work / x['id'] / 'run.log')}")
    try:
        q = Comfy(cfg["comfy_url"])._req("/queue", timeout=5)
        running = q.get("queue_running", [])
        busy = q.get("queue_running", [])
        note = "  (a job no detached run owns: started by hand or by an old script)" if busy and not running else ""
        print(f"ComfyUI: {'busy' if busy else 'idle'}, {len(q.get('queue_pending', []))} waiting  @{time.strftime('%H:%M')}{note}")
    except PipelineError:
        print("ComfyUI: not reachable")


if __name__ == "__main__":
    run_main(main)
