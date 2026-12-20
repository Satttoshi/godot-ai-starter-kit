"""One image with the latest preview of several assets, labelled, for quick approval.

    python contact_sheet.py --ids wooden_stool,crt_monitor,oil_barrel [--out sheet.png]
    python contact_sheet.py --status needs_review
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time

import manifest as mf
from common import SCRIPTS_DIR, PipelineError, load_config, log, project_path, run_main


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", help="comma-separated asset ids")
    ap.add_argument("--status", help="all assets with this status")
    ap.add_argument("--out")
    a = ap.parse_args()
    cfg = load_config()
    m = mf.load()
    if a.ids:
        assets = [mf.get(m, i.strip()) or {"id": i.strip(), "status": "missing"} for i in a.ids.split(",")]
    elif a.status:
        assets = [x for x in m["assets"] if x["status"] == a.status]
    else:
        raise PipelineError("Say which assets: --ids a,b,c or --status needs_review")
    work = project_path(cfg["work_dir"])
    items = []
    for x in assets:
        prev = work / x["id"] / f"attempt-{x.get('attempts') or 0}" / "thumbs" / "preview.png"
        if prev.exists():
            items.append({"image": str(prev), "label": f"{x['id']} ({x['status']})"})
        else:
            log(f"skipping {x['id']}: no preview found")
    if not items:
        raise PipelineError("None of those assets has a preview image yet.")
    out = a.out or str(work / f"contact_sheet_{time.strftime('%Y%m%d_%H%M%S')}.png")
    items_file = work / "_contact_items.json"
    items_file.write_text(json.dumps(items), encoding="utf-8")
    p = subprocess.run([cfg["blender"], "-b", "--factory-startup", "--python",
                        str(SCRIPTS_DIR / "blender_contact_sheet.py"), "--", "--out", out, "--items", str(items_file)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    if "SHEET_OK" not in (p.stdout or ""):
        raise PipelineError("Blender failed to render the contact sheet.", (p.stdout + p.stderr)[-1500:])
    print(f"CONTACT_SHEET {out}")


if __name__ == "__main__":
    run_main(main)
