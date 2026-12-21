"""The model manifest (assets/models.json): every Meshy model in the game, props and characters.

    python manifest.py list [--kind prop|character]
    python manifest.py show --id oil_barrel
    python manifest.py set-status --id oil_barrel --status approved [--note "..."]
    python manifest.py attempt --id oil_barrel --prompt "..." --kind prop     (count a new full attempt; refuses past max)

Statuses: generating, needs_review, approved, rejected, flagged.
Edit it only through these scripts. The meshy.* task ids let a model be re-downloaded, remeshed,
re-rigged or animated later without paying for it again.
"""
from __future__ import annotations

import argparse
import json

from common import PipelineError, check_id, load_config, project_path, run_main, write_json

STATUSES = ("generating", "needs_review", "approved", "rejected", "flagged")
FIELDS = ("id", "kind", "prompt", "status", "path", "height_m", "triangles", "collision", "animations",
          "meshy", "attempts", "note")


def manifest_path():
    return project_path(load_config()["manifest"])


def load() -> dict:
    p = manifest_path()
    if not p.exists():
        return {"version": 1, "models": []}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise PipelineError(f"The manifest {p} is not valid JSON ({e}).", "Fix the syntax or restore it from git.")


def save(m: dict):
    m["models"].sort(key=lambda a: a["id"])
    m["models"] = [{k: a.get(k) for k in FIELDS if a.get(k) is not None} for a in m["models"]]
    write_json(manifest_path(), m)


def get(m: dict, asset_id: str) -> dict | None:
    return next((a for a in m["models"] if a["id"] == asset_id), None)


def upsert(asset_id: str, meshy: dict | None = None, **fields) -> dict:
    check_id(asset_id)
    m = load()
    e = get(m, asset_id)
    if e is None:
        e = {"id": asset_id, "attempts": 0, "status": "generating", "meshy": {}}
        m["models"].append(e)
    e.update({k: v for k, v in fields.items() if v is not None})
    if meshy:
        e.setdefault("meshy", {}).update({k: v for k, v in meshy.items() if v})
    save(m)
    return e


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    l = sub.add_parser("list"); l.add_argument("--kind", choices=("prop", "character"))
    s = sub.add_parser("show"); s.add_argument("--id", required=True)
    st = sub.add_parser("set-status"); st.add_argument("--id", required=True)
    st.add_argument("--status", required=True, choices=STATUSES); st.add_argument("--note")
    at = sub.add_parser("attempt"); at.add_argument("--id", required=True); at.add_argument("--prompt", required=True)
    at.add_argument("--kind", required=True, choices=("prop", "character")); at.add_argument("--force", action="store_true")
    a = ap.parse_args()
    m = load()

    if a.cmd == "list":
        for e in m["models"]:
            if a.kind and e.get("kind") != a.kind:
                continue
            print(f"{e['id']:<24} {e.get('kind', '?'):<10} {e['status']:<13} {e.get('path', '-')}")
        if not m["models"]:
            print("(no models yet)")
        return
    e = get(m, a.id)
    if a.cmd == "show":
        if e is None:
            raise PipelineError(f"No model '{a.id}'.", "Run: python manifest.py list")
        print(json.dumps(e, indent=2))
    elif a.cmd == "set-status":
        if e is None:
            raise PipelineError(f"No model '{a.id}'.", "Run: python manifest.py list")
        upsert(a.id, status=a.status, note=a.note)
        print(f"{a.id}: {a.status}")
    elif a.cmd == "attempt":
        n = (e or {}).get("attempts", 0)
        limit = load_config()["spending"]["max_attempts"]
        if n >= limit and not a.force:
            upsert(a.id, status="flagged")
            raise PipelineError(f"{a.id} already had {n} full attempts (limit {limit}); marked flagged.",
                                "Stop spending credits. Show the user the attempts and ask; --force only if they say so.")
        upsert(a.id, kind=a.kind, prompt=a.prompt, attempts=n + 1, status="generating")
        print(f"{a.id}: attempt {n + 1} of {limit}")


if __name__ == "__main__":
    run_main(main)
