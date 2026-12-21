"""Build particle effects from recipes and film them for review.

    python make_vfx.py --id land_dust            # build res://vfx/land_dust/land_dust.tscn and film it
    python make_vfx.py --id land_dust --no-film  # build only
    python make_vfx.py --all                     # rebuild and film every effect (after style or archetype changes)
    python make_vfx.py --check --id land_dust    # validate the recipe, change nothing
    python make_vfx.py --sprites                 # redraw the shared sprite set
    python make_vfx.py --showcase                # rewrite the review stage scene (vfx/showcase.tscn)

The recipe is vfx/<id>/<id>.json. Ends with `RESULT {json}` on success, or a
FAILED: / TRY: block (exit code 2) that says what to change.
"""
from __future__ import annotations

import argparse
import json
import re
import socket
import time
from pathlib import Path

import common  # noqa: F401  (puts <kit>/lib on sys.path)
import gamekit  # noqa: E402
from common import (PROJECT_DIR, SKILL_DIR, PipelineError, godot_problems, load_config, log, read_json,
                    res_path, run_godot, run_main, write_json)
from expand import expand


def editor_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 6550), timeout=1):  # MCP Toolkit editor plugin
            return True
    except OSError:
        return False


def effect_dir(cfg: dict, effect_id: str) -> Path:
    return PROJECT_DIR / cfg["vfx_dir"] / effect_id


def all_ids(cfg: dict) -> list[str]:
    root = PROJECT_DIR / cfg["vfx_dir"]
    return sorted(p.parent.name for p in root.glob("*/*.json") if p.stem == p.parent.name)


def result_of(out: str, marker: str, what: str) -> dict:
    m = re.search(rf"^{marker}_OK (\{{.*\}})", out, re.M)
    if m:
        return json.loads(m.group(1))
    fail = re.search(rf"^{marker}_FAIL (.*)", out, re.M)
    problems = godot_problems(out)
    raise PipelineError(f"{what} failed: " + (fail.group(1) if fail else "Godot gave no result."),
                        ("Godot's output:\n" + "\n".join(problems[-12:] or out.splitlines()[-12:])))


def check_sprites(cfg: dict) -> None:
    missing = []
    for name in cfg["sprites"]:
        png = PROJECT_DIR / cfg["sprites_dir"].replace("res://", "") / f"{name}.png"
        if not png.exists() or not png.with_name(png.name + ".import").exists():
            missing.append(name)
    if missing:
        raise PipelineError("Sprites are missing or not imported yet: " + ", ".join(missing) + ".",
                            "Run `python make_vfx.py --sprites`, then let the Godot editor import them "
                            "(MCP tool editor_refresh, or click into the editor window).")


def make_sprites(cfg: dict) -> None:
    out = run_godot(cfg, "make_sprites.gd", [cfg["sprites_dir"]])
    if "SPRITES_OK" not in out:
        raise PipelineError("Could not draw the sprites.", "Godot's output:\n" + "\n".join(out.splitlines()[-12:]))
    log("Sprites written to " + cfg["sprites_dir"])
    if editor_open():
        log("The editor is open: call the MCP tool editor_refresh so it imports them, then build.")
    else:
        log("Importing in headless Godot...")
        run_godot(cfg, "make_sprites.gd", [cfg["sprites_dir"]], extra=["--import"], timeout=600)


def update_manifest(cfg: dict, spec: dict, recipe: dict, scene: str) -> None:
    path = PROJECT_DIR / cfg["manifest"]
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"effects": {}}
    old = manifest["effects"].get(spec["id"], {})
    manifest["effects"][spec["id"]] = {
        "scene": scene,
        "kind": spec["kind"],
        "description": recipe.get("description", ""),
        "duration_s": spec["duration_s"] if spec["kind"] == "one_shot" else None,
        "particles": spec["particles"],
        "layers": len(spec["layers"]),
        # Where the review stage puts it: metres above the ground, turned by this many degrees.
        "height_m": spec["preview"]["height_m"],
        "yaw_deg": spec["preview"]["yaw_deg"],
        # A rebuild changes the look, so it has to be looked at again.
        "status": "needs_review",
        "note": old.get("note", "") if old.get("status") == "needs_review" else "",
        "updated": time.strftime("%Y-%m-%d"),
    }
    manifest["effects"] = dict(sorted(manifest["effects"].items()))
    write_json(path, manifest)


def make_one(cfg: dict, style: dict, archetypes: dict, effect_id: str, film: bool, check_only: bool) -> dict:
    folder = effect_dir(cfg, effect_id)
    recipe_path = folder / f"{effect_id}.json"
    recipe = read_json(recipe_path, f"The recipe for '{effect_id}'")
    if recipe.get("id") != effect_id:
        raise PipelineError(f"The recipe in {recipe_path} says id {recipe.get('id')!r}, but its folder is '{effect_id}'.",
                            "Make the two match.")
    spec, warnings = expand(recipe, style, archetypes, cfg)
    for w in warnings:
        log("WARNING " + w)
    summary = {"id": effect_id, "kind": spec["kind"], "duration_s": spec["duration_s"],
               "particles": spec["particles"], "layers": len(spec["layers"]), "warnings": warnings}
    if check_only:
        return summary

    work = PROJECT_DIR / cfg["work_dir"] / effect_id
    work.mkdir(parents=True, exist_ok=True)
    spec_path = work / "spec.json"
    write_json(spec_path, spec)
    scene_path = folder / f"{effect_id}.tscn"
    scene_res = res_path(scene_path)

    log(f"{effect_id}: building {scene_res}")
    out = run_godot(cfg, "build_vfx.gd", [str(spec_path), scene_res, cfg["effect_script"]])
    result_of(out, "BUILD", f"Building '{effect_id}'")
    update_manifest(cfg, spec, recipe, scene_res)
    summary["scene"] = scene_res

    if film:
        fc = cfg["film"]
        if spec["kind"] == "one_shot":
            times = [round(f * spec["duration_s"], 3) for f in fc["one_shot_fractions"]]
        else:
            times = fc["continuous_times_s"]
        strip = work / "strip.png"
        film_path = work / "film.json"
        write_json(film_path, {"scene": scene_res, "out": str(strip), "fps": fc["fps"], "tile_px": fc["tile_px"],
                               "times_s": times, **spec["preview"]})
        log(f"{effect_id}: filming (a small Godot window opens for a few seconds)")
        out = run_godot(cfg, "film_vfx.gd", [str(film_path)], window=True,
                        extra=["--fixed-fps", str(fc["fps"]), "--resolution", "320x180", "--position", "40,40"])
        result_of(out, "FILM", f"Filming '{effect_id}'")
        summary["strip"] = str(strip)
        summary["strip_times_s"] = times
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", help="effect id (folder name under vfx/)")
    ap.add_argument("--all", action="store_true", help="every effect that has a recipe")
    ap.add_argument("--no-film", action="store_true", help="build without filming")
    ap.add_argument("--check", action="store_true", help="validate the recipe only")
    ap.add_argument("--sprites", action="store_true", help="redraw the shared sprites")
    ap.add_argument("--showcase", action="store_true", help="rewrite the review stage scene")
    a = ap.parse_args()
    cfg = load_config()
    if a.sprites:
        make_sprites(cfg)
        return 0
    if a.showcase:
        out = run_godot(cfg, "build_showcase.gd", [cfg["showcase_scene"], cfg["showcase_script"]])
        print("RESULT " + json.dumps(result_of(out, "SHOWCASE", "Writing the review stage")), flush=True)
        return 0
    if not a.id and not a.all:
        ap.error("give --id <effect> or --all")
    style = read_json(gamekit.skill_file("make-vfx", "style.json"), "style.json")
    archetypes = read_json(gamekit.skill_file("make-vfx", "archetypes.json"), "archetypes.json")
    if not a.check:
        check_sprites(cfg)
    ids = all_ids(cfg) if a.all else [a.id]
    if not ids:
        raise PipelineError("No recipes found under vfx/.", "Write vfx/<id>/<id>.json first (see SKILL.md).")
    results = [make_one(cfg, style, archetypes, i, film=not a.no_film, check_only=a.check) for i in ids]
    for r in results:
        print("RESULT " + json.dumps(r), flush=True)
    return 0


if __name__ == "__main__":
    run_main(main)
