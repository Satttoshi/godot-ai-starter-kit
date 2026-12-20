"""Build lighting looks from recipes and photograph the game under them.

    python light_scene.py --id golden_hour                  # build world/lighting/golden_hour.tscn, photograph it
    python light_scene.py --id golden_hour dusk --current   # several looks side by side, plus the game as it is now
    python light_scene.py --current                         # photograph the game's lighting as it is now
    python light_scene.py --all                             # every look that has a recipe
    python light_scene.py --id dusk --no-film               # build only
    python light_scene.py --id dusk --check                 # validate the recipe, change nothing
    python light_scene.py --list                            # the looks, and which one the game uses

The recipe is world/lighting/<id>.json. Ends with `RESULT {json}` on success, or a
FAILED: / TRY: block (exit code 2) that says what to change.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from common import (PROJECT_DIR, PipelineError, godot_problems, load_config, log, read_json, res_path,
                    run_godot, run_main, write_json)
from expand import expand

MAX_LOOKS_PER_SHEET = 4


def looks_dir(cfg: dict) -> Path:
    return PROJECT_DIR / cfg["looks_dir"]


def all_ids(cfg: dict) -> list[str]:
    return sorted(p.stem for p in looks_dir(cfg).glob("*.json"))


def look_in_use(cfg: dict) -> str | None:
    """The look the game scene instances, read from the scene file."""
    scene = PROJECT_DIR / cfg["game_scene"].replace("res://", "")
    if not scene.exists():
        return None
    m = re.search(r'path="res://%s/([a-z0-9_]+)\.tscn"' % re.escape(cfg["looks_dir"]),
                  scene.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def result_of(out: str, marker: str, what: str) -> dict:
    m = re.search(rf"^{marker}_OK (\{{.*\}})", out, re.M)
    if m:
        return json.loads(m.group(1))
    fail = re.search(rf"^{marker}_FAIL (.*)", out, re.M)
    problems = godot_problems(out)
    raise PipelineError(f"{what} failed: " + (fail.group(1) if fail else "Godot gave no result."),
                        ("Godot's output:\n" + "\n".join(problems[-12:] or out.splitlines()[-12:])))


def build_one(cfg: dict, look_id: str, check_only: bool) -> dict:
    recipe_path = looks_dir(cfg) / f"{look_id}.json"
    recipe = read_json(recipe_path, f"The recipe for '{look_id}'")
    if recipe.get("id") != look_id:
        raise PipelineError(f"The recipe in {recipe_path} says id {recipe.get('id')!r}, but its file is '{look_id}'.",
                            "Make the two match.")
    spec, warnings = expand(recipe)
    for w in warnings:
        log(f"WARNING {look_id}: {w}")
    summary = {"id": look_id, "warnings": warnings}
    if check_only:
        return summary
    work = PROJECT_DIR / cfg["work_dir"] / look_id
    spec_path = work / "spec.json"
    write_json(spec_path, spec)
    scene_res = res_path(looks_dir(cfg) / f"{look_id}.tscn")
    log(f"{look_id}: building {scene_res}")
    out = run_godot(cfg, "build_look.gd", [str(spec_path), scene_res])
    built = result_of(out, "BUILD", f"Building '{look_id}'")
    summary.update(scene=scene_res, towards_sun=built["towards_sun"])
    return summary


def film(cfg: dict, ids: list[str], with_current: bool) -> dict:
    work = PROJECT_DIR / cfg["work_dir"]
    looks = []
    if with_current:
        looks.append({"id": "current", "scene": "", "out_dir": str(work / "current")})
    for look_id in ids:
        looks.append({"id": look_id, "scene": res_path(looks_dir(cfg) / f"{look_id}.tscn"),
                      "out_dir": str(work / look_id)})
    if len(looks) > MAX_LOOKS_PER_SHEET:
        raise PipelineError(f"{len(looks)} looks don't fit side by side (at most {MAX_LOOKS_PER_SHEET}).",
                            "Compare fewer at a time; keep the favourite and run the rest against it.")
    if not cfg["views"]:
        raise PipelineError("There are no viewpoints to photograph from.",
                            "Add views to .claude/skills/light-scene/config.json (see \"Changing the viewpoints\" "
                            "in SKILL.md), or build without pictures: --no-film.")
    scene_file = PROJECT_DIR / cfg["game_scene"].replace("res://", "")
    if not scene_file.exists():
        raise PipelineError(f"The game scene {cfg['game_scene']} does not exist yet.",
                            "Set game_scene in .claude/skills/light-scene/config.json, or build without pictures: --no-film.")
    fc = cfg["film"]
    film_path = work / "film.json"
    write_json(film_path, {"scene": cfg["game_scene"], "looks": looks, "views": cfg["views"],
                           "compare_out": str(work / "compare.png"), **fc})
    log("photographing (a Godot window opens for a few seconds)")
    width, height = fc["shot_px"]
    out = run_godot(cfg, "film_look.gd", [str(film_path)], window=True, timeout=300,
                    extra=["--fixed-fps", "60", "--resolution", f"{width}x{height}", "--position", "40,40"])
    return result_of(out, "FILM", "Photographing")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", nargs="+", default=[], help="look ids (file names under world/lighting/)")
    ap.add_argument("--all", action="store_true", help="every look that has a recipe")
    ap.add_argument("--current", action="store_true", help="also photograph the game's lighting as it is now")
    ap.add_argument("--no-film", action="store_true", help="build without photographing")
    ap.add_argument("--check", action="store_true", help="validate the recipes only")
    ap.add_argument("--list", action="store_true", help="list the looks and the one in use")
    a = ap.parse_args()
    cfg = load_config()
    if a.list:
        print("RESULT " + json.dumps({"looks": all_ids(cfg), "in_use": look_in_use(cfg)}), flush=True)
        return 0
    ids = all_ids(cfg) if a.all else a.id
    if not ids and not a.current:
        ap.error("give --id <look> [<look> ...], --all or --current")
    if a.all and not ids:
        raise PipelineError("No recipes found under world/lighting/.", "Write world/lighting/<id>.json first (see SKILL.md).")
    result = {"looks": [build_one(cfg, i, a.check) for i in ids], "in_use": look_in_use(cfg)}
    if not a.check and not a.no_film:
        result.update(film(cfg, ids, a.current))
    print("RESULT " + json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    run_main(main)
