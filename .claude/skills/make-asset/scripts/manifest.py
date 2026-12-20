"""The asset manifest (assets/props/manifest.json) the game reads.

    python manifest.py list
    python manifest.py show --id wooden_stool
    python manifest.py set-status --id wooden_stool --status approved [--note "..."]
    python manifest.py reset-attempts --id wooden_stool      (only after the user asks for more tries)

Statuses: generating, needs_review, approved, rejected, flagged, failed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from common import PipelineError, load_config, project_path, run_main

STATUSES = ("generating", "needs_review", "approved", "rejected", "flagged", "failed")
ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
FIELDS = ("id", "prompt", "height_m", "tri_budget", "seed", "status", "path", "attempts", "triangles", "shape", "normal_strength", "collision", "note")


def manifest_path() -> Path:
    return project_path(load_config()["manifest"])


def load() -> dict:
    p = manifest_path()
    if not p.exists():
        return {"version": 1, "assets": []}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise PipelineError(f"The manifest file {p} is not valid JSON ({e}).",
                            "It was probably edited by hand. Fix the syntax error (or restore it from git) and retry.")


def save(m: dict):
    p = manifest_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    m["assets"].sort(key=lambda a: a["id"])
    m["assets"] = [{k: a.get(k) for k in FIELDS} for a in m["assets"]]
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, p)


def check_id(asset_id: str):
    if not ID_RE.match(asset_id):
        raise PipelineError(f"'{asset_id}' is not a valid asset id.",
                            "Use lowercase snake_case starting with a letter, e.g. wooden_stool, crt_monitor_2.")


def get(m: dict, asset_id: str) -> dict | None:
    return next((a for a in m["assets"] if a["id"] == asset_id), None)


def upsert(asset_id: str, **fields) -> dict:
    m = load()
    a = get(m, asset_id)
    if a is None:
        a = {k: None for k in FIELDS}
        a.update(id=asset_id, attempts=0, note="")
        m["assets"].append(a)
    a.update({k: v for k, v in fields.items() if k in FIELDS})
    save(m)
    return a


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    s = sub.add_parser("show"); s.add_argument("--id", required=True)
    s = sub.add_parser("set-status"); s.add_argument("--id", required=True)
    s.add_argument("--status", required=True, choices=STATUSES); s.add_argument("--note")
    s = sub.add_parser("reset-attempts"); s.add_argument("--id", required=True)
    a = ap.parse_args()
    m = load()
    if a.cmd == "list":
        for x in m["assets"]:
            print(f"{x['id']:<28} {x['status']:<13} tries={x.get('attempts')}  {x.get('path') or ''}")
        return
    entry = get(m, a.id)
    if entry is None:
        raise PipelineError(f"No asset with id '{a.id}' in the manifest.", "Run: python manifest.py list")
    if a.cmd == "show":
        print(json.dumps(entry, indent=2))
    elif a.cmd == "set-status":
        upsert(a.id, status=a.status, **({"note": a.note} if a.note is not None else {}))
        print(f"{a.id}: status -> {a.status}")
    elif a.cmd == "reset-attempts":
        upsert(a.id, attempts=0)
        print(f"{a.id}: attempts reset to 0")


if __name__ == "__main__":
    run_main(main)
