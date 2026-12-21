"""The credit ledger: every paid Meshy call, written down BEFORE it is made.

    python ledger.py check --id oil_barrel --credits 26       # may I spend this without asking? (OK / ASK)
    python ledger.py start --id oil_barrel --step image --credits 6    # prints the request_id to pass to Meshy
    python ledger.py task  --request oil_barrel-image-1 --task <task_id>
    python ledger.py done  --request oil_barrel-image-1 [--failed]
    python ledger.py show  [--id oil_barrel] [--open]
    python ledger.py spent [--id oil_barrel] [--hours 12]

Why: a Meshy call whose result is unknown (crash, timeout, lost context) may still finish. Retrying it with
the SAME request_id returns that same task and costs nothing; a new request_id pays again. So every call is
started here first, and after a crash `show --open` lists the calls to re-send with their old request_id.
The ledger lives in the work dir (.dump/meshy-asset/ledger.json, local, git-ignored).
"""
from __future__ import annotations

import argparse
import json
import time

from common import PipelineError, check_id, load_config, project_path, run_main, write_json

STEPS = ("image", "model", "texture", "remesh", "resize", "rig_check", "rig", "animate", "motion")


def path():
    return project_path(load_config()["work_dir"]) / "ledger.json"


def load() -> list[dict]:
    p = path()
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise PipelineError(f"The ledger {p} is not valid JSON ({e}).", "Fix the syntax by hand; don't delete it.")


def find(entries: list[dict], request: str) -> dict:
    e = next((e for e in entries if e["request_id"] == request), None)
    if e is None:
        raise PipelineError(f"No ledger entry with request_id '{request}'.", "Run: python ledger.py show --open")
    return e


def spent(entries, asset_id=None, hours=None) -> int:
    cut = time.time() - hours * 3600 if hours else 0
    return sum(e["credits"] for e in entries
               if e["status"] != "failed" and (asset_id is None or e["id"] == asset_id) and e["t"] >= cut)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("--id", required=True); c.add_argument("--credits", type=int, required=True)
    s = sub.add_parser("start"); s.add_argument("--id", required=True); s.add_argument("--step", required=True, choices=STEPS)
    s.add_argument("--credits", type=int, required=True); s.add_argument("--note", default="")
    t = sub.add_parser("task"); t.add_argument("--request", required=True); t.add_argument("--task", required=True)
    d = sub.add_parser("done"); d.add_argument("--request", required=True); d.add_argument("--failed", action="store_true")
    sh = sub.add_parser("show"); sh.add_argument("--id"); sh.add_argument("--open", action="store_true")
    sp = sub.add_parser("spent"); sp.add_argument("--id"); sp.add_argument("--hours", type=float)
    a = ap.parse_args()
    cfg = load_config()
    lim = cfg["spending"]
    entries = load()

    if a.cmd == "check":
        per_asset = spent(entries, a.id) + a.credits
        session = spent(entries, hours=12) + a.credits
        reasons = []
        if per_asset > lim["ask_above_credits_per_asset"]:
            reasons.append(f"{a.id} would reach {per_asset} credits (limit {lim['ask_above_credits_per_asset']} per asset)")
        if session > lim["ask_above_credits_per_session"]:
            reasons.append(f"the last 12 h would reach {session} credits (limit {lim['ask_above_credits_per_session']})")
        print(("ASK " + "; ".join(reasons)) if reasons else f"OK {a.id}: {per_asset} credits for this asset, {session} in the last 12 h")
        return

    if a.cmd == "start":
        check_id(a.id)
        n = 1 + sum(1 for e in entries if e["id"] == a.id and e["step"] == a.step)
        req = f"{a.id}-{a.step}-{n}-{int(time.time()) % 100000}"
        entries.append({"request_id": req, "id": a.id, "step": a.step, "credits": a.credits, "task_id": None,
                        "status": "started", "note": a.note, "t": int(time.time()),
                        "when": time.strftime("%Y-%m-%d %H:%M")})
        write_json(path(), entries)
        print(req)
        return

    if a.cmd == "task":
        e = find(entries, a.request)
        e["task_id"], e["status"] = a.task, "running"
        write_json(path(), entries)
        print(f"{a.request} -> task {a.task}")
        return

    if a.cmd == "done":
        e = find(entries, a.request)
        e["status"] = "failed" if a.failed else "succeeded"
        write_json(path(), entries)
        print(f"{a.request}: {e['status']}")
        return

    if a.cmd == "show":
        rows = [e for e in entries if (a.id is None or e["id"] == a.id) and (not a.open or e["status"] in ("started", "running"))]
        for e in rows:
            print(f"{e['when']}  {e['id']:<22} {e['step']:<9} {e['credits']:>4} cr  {e['status']:<9} "
                  f"request={e['request_id']} task={e['task_id'] or '-'}  {e['note']}")
        if not rows:
            print("(nothing)" if not a.open else "(no open calls)")
        return

    if a.cmd == "spent":
        print(spent(entries, a.id, a.hours))


if __name__ == "__main__":
    run_main(main)
