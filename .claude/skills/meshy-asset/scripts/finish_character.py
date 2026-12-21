"""Put a rigged Meshy character and its animation clips into res://assets/characters/<id>/.

    python finish_character.py --id jogger --model <FETCHED rigged.glb> [--height 1.7]
        [--anim walk=<FETCHED walk.glb>:loop] [--anim wave=<FETCHED wave.glb>] ...
        [--image-task T] [--model-task T] [--rig-task T] [--prompt "..."]

  assets/characters/<id>/<id>.glb          the rigged character (imported as a scene)
  assets/characters/<id>/anims/<name>.glb  one clip each, imported as an AnimationLibrary holding
                                           one animation called <name> (":loop" makes it loop)

Each clip comes from the same rig as the character, so its tracks fit the character's skeleton as they are:
add the libraries to the character's AnimationPlayer in the editor (see SKILL.md). The import settings are
written before the file lands, the same thing the Import dock's "Import As: Animation Library" writes.
Add clips later by running it again with only the new --anim (the character file is kept if --model is left out).
Ends with  RESULT {json}.
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
from pathlib import Path

import manifest as mf
from common import PROJECT_DIR, PipelineError, check_id, editor_open, load_config, log, project_path, run_main
from godot_check import check_character, measure

ANIM_NAME_OK = set("abcdefghijklmnopqrstuvwxyz0123456789_")


def read_glb(p: Path) -> tuple[dict, bytes]:
    data = p.read_bytes()
    if data[:4] != b"glTF" or data[16:20] != b"JSON":
        raise PipelineError(f"{p.name} is not a binary glTF (.glb) file.", "Download the clip again with format glb.")
    n = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + n]), data[20 + n:]


def write_glb(p: Path, gltf: dict, rest: bytes):
    js = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    js += b" " * (-len(js) % 4)
    out = b"glTF" + struct.pack("<II", 2, 12 + 8 + len(js) + len(rest)) + struct.pack("<I", len(js)) + b"JSON" + js + rest
    tmp = p.with_suffix(".glb.tmp")
    tmp.write_bytes(out)
    tmp.replace(p)


def import_settings(names: list[str], loop: bool) -> str:
    sub = {"animations": {n: {"settings/loop_mode": 1 if loop else 0} for n in names}}
    return ('[remap]\n\nimporter="animation_library"\ntype="AnimationLibrary"\n\n'
            '[params]\n\n_subresources=' + json.dumps(sub) + "\n")


def add_clip(src: Path, dest: Path, name: str, loop: bool) -> list[str]:
    gltf, rest = read_glb(src)
    anims = gltf.get("animations") or []
    if not anims:
        raise PipelineError(f"The clip for '{name}' contains no animation.", "Download it again from the animate task.")
    names = [name] if len(anims) == 1 else [f"{name}_{i}" for i in range(len(anims))]
    for a, n in zip(anims, names):
        a["name"] = n
    dest.parent.mkdir(parents=True, exist_ok=True)
    imp = dest.with_name(dest.name + ".import")
    if not imp.exists():  # first time: tell Godot to import it as an AnimationLibrary, before the file appears
        imp.write_text(import_settings(names, loop), encoding="utf-8", newline="\n")
    write_glb(dest, gltf, rest)
    return names


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True)
    ap.add_argument("--model", help="the rigged character GLB (leave out to only add clips)")
    ap.add_argument("--height", type=float, help="expected height in metres (as given to rig_model)")
    ap.add_argument("--anim", action="append", default=[], help="name=path[:loop]")
    ap.add_argument("--image-task"); ap.add_argument("--model-task"); ap.add_argument("--rig-task"); ap.add_argument("--prompt")
    a = ap.parse_args()
    check_id(a.id)
    cfg = load_config()
    base = project_path(cfg["characters_dir"]) / a.id
    dest = base / f"{a.id}.glb"
    old = mf.get(mf.load(), a.id) or {}

    if a.model:
        src = Path(a.model)
        if not src.exists():
            raise PipelineError(f"Downloaded model not found: {src}", "Run fetch.py first and pass the FETCHED path.")
        base.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    elif not dest.exists():
        raise PipelineError(f"{a.id} has no character file yet.", "Pass --model with the rigged GLB.")
    info = check_character(cfg, dest, a.height or old.get("height_m"))

    clips = dict((c["name"], c) for c in (old.get("animations") or []))
    for spec in a.anim:
        if "=" not in spec:
            raise PipelineError(f"--anim '{spec}' should look like walk=C:/path/walk.glb[:loop].")
        name, path = spec.split("=", 1)
        loop = path.endswith(":loop")
        path = path[: -len(":loop")] if loop else path
        if not name or set(name) - ANIM_NAME_OK:
            raise PipelineError(f"Clip name '{name}' must be lowercase snake_case (walk, run, wave_hello).")
        clip = base / "anims" / f"{name}.glb"
        names = add_clip(Path(path), clip, name, loop)
        lib = measure(cfg, clip, library=True)
        entry = {"name": name, "path": "res://" + clip.relative_to(PROJECT_DIR).as_posix(), "loop": loop,
                 "animations": names}
        if lib.get("library"):
            for n, v in lib["animations"].items():
                entry["length_s"] = round(v["length"], 2)
                entry["travel"] = round(v["travel"], 3)
        clips[name] = entry
        log(f"clip {name}: {entry['path']} ({'loops' if loop else 'plays once'})")

    res_path = "res://" + dest.relative_to(PROJECT_DIR).as_posix()
    mf.upsert(a.id, kind="character", prompt=a.prompt, status="needs_review", path=res_path,
              height_m=a.height or old.get("height_m") or round(info["aabb_size"][1], 2),
              triangles=info["triangles"], animations=list(clips.values()),
              meshy={"image_task": a.image_task, "model_task": a.model_task, "rig_task": a.rig_task})
    print("RESULT " + json.dumps({"id": a.id, "path": res_path, "height_m": round(info["aabb_size"][1], 3),
                                  "triangles": info["triangles"], "skeleton": info["skeletons"][0],
                                  "animations_in_model": info["animations"], "clips": list(clips.values()),
                                  "editor_open": editor_open()}))


if __name__ == "__main__":
    run_main(main)
