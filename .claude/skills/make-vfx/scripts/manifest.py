"""Read or update the effect list (vfx/manifest.json).

    python manifest.py list
    python manifest.py show --id land_dust
    python manifest.py set-status --id land_dust --status approved
    python manifest.py set-status --id land_dust --status rejected --note "too big, reads as a smoke bomb"
    python manifest.py remove --id land_dust        # forgets the entry; delete the folder yourself

Statuses: needs_review (set by every build), approved, rejected.
"""
from __future__ import annotations

import argparse
import json

from common import PROJECT_DIR, PipelineError, load_config, read_json, run_main, write_json

STATUSES = ("needs_review", "approved", "rejected")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("list", "show", "set-status", "remove"))
    ap.add_argument("--id")
    ap.add_argument("--status", choices=STATUSES)
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    cfg = load_config()
    path = PROJECT_DIR / cfg["manifest"]
    manifest = read_json(path, "The effect list") if path.exists() else {"effects": {}}
    effects = manifest["effects"]

    if a.command == "list":
        if not effects:
            print("No effects yet.")
        for effect_id, e in effects.items():
            length = f"{e['duration_s']} s" if e.get("duration_s") else "continuous"
            note = f"  ({e['note']})" if e.get("note") else ""
            print(f"{effect_id:<22} {e['status']:<13} {length:<11} {e['particles']:>3} particles  {e.get('description', '')}{note}")
        return 0

    if not a.id:
        ap.error("--id is required")
    if a.id not in effects:
        raise PipelineError(f"No effect called '{a.id}' in the list.", "Known: " + (", ".join(effects) or "none") + ".")
    if a.command == "show":
        print(json.dumps(effects[a.id], indent=2))
    elif a.command == "set-status":
        if not a.status:
            ap.error("--status is required")
        effects[a.id]["status"] = a.status
        effects[a.id]["note"] = a.note
        write_json(path, manifest)
        print(f"{a.id}: {a.status}" + (f" ({a.note})" if a.note else ""))
    elif a.command == "remove":
        del effects[a.id]
        write_json(path, manifest)
        print(f"{a.id}: removed from the list. Its folder under {cfg['vfx_dir']}/ is still there.")
    return 0


if __name__ == "__main__":
    run_main(main)
