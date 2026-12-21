"""Download a file Meshy made (a reference picture, a model, a rigged character or an animation clip).

    python fetch.py --id oil_barrel --url "<url from get_task or download_model>" --name image.png
    python fetch.py --id jogger --url "<url>" --name rigged.glb

Saves into .dump/meshy-asset/<id>/<name> and prints  FETCHED <absolute path>.
A zip (Meshy zips some formats) is unpacked next to it and the first model file in it is printed.
Links expire: if a download fails with 403/404, ask get_task / download_model again for a fresh link.
"""
from __future__ import annotations

import argparse
import shutil
import time
import urllib.error
import urllib.request
import zipfile

from common import PipelineError, check_id, load_config, log, run_main, work_dir

MODEL_EXT = (".glb", ".gltf", ".fbx", ".obj")


def download(url: str, dest):
    tmp = dest.with_suffix(dest.suffix + ".part")
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "godot-asset-pipeline"})
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f)
            tmp.replace(dest)
            return
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 410):
                raise PipelineError(f"The download link was refused (HTTP {e.code}); Meshy links expire.",
                                    "Call get_task (or download_model) again for a fresh link and re-run fetch.py.")
            last = e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
        time.sleep(3 * (attempt + 1))
    raise PipelineError(f"The download failed three times ({last}).", "Check the internet connection and re-run.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--name", required=True, help="file name to save as, e.g. image.png, model.glb, anim_wave.glb")
    a = ap.parse_args()
    check_id(a.id)
    dest = work_dir(load_config(), a.id) / a.name
    log(f"Downloading {a.name} ...")
    download(a.url, dest)
    if zipfile.is_zipfile(dest):
        out = dest.with_suffix("")
        with zipfile.ZipFile(dest) as z:
            z.extractall(out)
        models = sorted(p for p in out.rglob("*") if p.suffix.lower() in MODEL_EXT)
        if models:
            dest = models[0]
    print(f"FETCHED {dest.resolve()}")


if __name__ == "__main__":
    run_main(main)
