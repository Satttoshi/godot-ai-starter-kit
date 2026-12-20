"""Turns a recipe (designer-level: archetypes, metres, seconds, colour names) into
the exact Godot properties the builder sets. All the judgement about what a value
means lives here; build_vfx.gd only applies what it is given.

Values starting with "@" are engine constants, resolved by name in Godot.
"""
from __future__ import annotations

import difflib
import math
import re

from common import PipelineError

KINDS = ("one_shot", "continuous")
EFFECT_KEYS = {"id", "kind", "description", "layers", "preview", "notes"}
PREVIEW_KEYS = {"frame_m", "height_m", "motion_mps", "view", "yaw_deg"}
LAYER_ONLY_KEYS = {"archetype", "name", "rate_per_s", "raw"}
EMIT_SHAPES = ("point", "sphere", "sphere_surface", "box", "ring")
EMIT_KEYS = {"shape", "radius_m", "inner_radius_m", "height_m", "extents_m"}
DIRECTIONS = {
    # name: (direction, default spread in degrees, flatness)
    "out": ([0, 1, 0], 180.0, 0.0),
    "up": ([0, 1, 0], 20.0, 0.0),
    "down": ([0, -1, 0], 20.0, 0.0),
    "hemisphere": ([0, 1, 0], 90.0, 0.0),
    "ground_ring": ([1, 0, 0], 180.0, 1.0),
}
ALIGNS = ("camera", "velocity", "flat")
BLENDS = {"mix": "@BLEND_MODE_MIX", "add": "@BLEND_MODE_ADD"}


def _suggest(word: str, options) -> str:
    close = difflib.get_close_matches(word, list(options), n=1)
    return f" (did you mean '{close[0]}'?)" if close else ""


def _fail(where: str, what: str, hint: str = ""):
    raise PipelineError(f"Recipe problem in {where}: {what}", hint)


def _pair(value, where: str, key: str) -> tuple[float, float]:
    """A number or [min, max] -> (min, max)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value), float(value)
    if (isinstance(value, list) and len(value) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)):
        lo, hi = float(value[0]), float(value[1])
        if lo > hi:
            _fail(where, f"'{key}' is [min, max] but {lo} is larger than {hi}.")
        return lo, hi
    _fail(where, f"'{key}' must be a number or [min, max], got {value!r}.")


def _vec3(value, where: str, key: str) -> list[float]:
    if isinstance(value, list) and len(value) == 3 and all(isinstance(v, (int, float)) for v in value):
        return [float(v) for v in value]
    _fail(where, f"'{key}' must be [x, y, z], got {value!r}.")


def _colour(value, style: dict, where: str) -> str:
    """A palette name or #rrggbb / #rrggbbaa -> '#rrggbbaa'."""
    if not isinstance(value, str):
        _fail(where, f"a colour must be a palette name or a hex string, got {value!r}.")
    hexval = style["palette"].get(value, value)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", hexval):
        _fail(where, f"unknown colour '{value}'{_suggest(value, style['palette'])}.",
              "Use a palette name from style.json (" + ", ".join(style["palette"]) + ") or a hex value like #ffd24a.")
    return (hexval + "ff")[:9].lower()


def _with_alpha(hexval: str, factor: float) -> str:
    alpha = round(int(hexval[7:9], 16) * max(0.0, min(1.0, factor)))
    return f"{hexval[:7]}{alpha:02x}"


def _curve(value, named: dict, where: str, key: str) -> list[list[float]]:
    if isinstance(value, str):
        if value not in named:
            _fail(where, f"unknown {key} '{value}'{_suggest(value, named)}.",
                  "Known names: " + ", ".join(named) + ". Or give points: [[0, 1], [1, 0]].")
        value = named[value]
    ok = (isinstance(value, list) and len(value) >= 2
          and all(isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p) for p in value))
    if not ok:
        _fail(where, f"'{key}' must be a name or a list of [time, value] points.")
    points = [[float(p[0]), float(p[1])] for p in value]
    if any(not 0 <= p[0] <= 1 or not 0 <= p[1] <= 1 for p in points):
        _fail(where, f"'{key}' points must stay between 0 and 1 on both axes.")
    if [p[0] for p in points] != sorted(p[0] for p in points):
        _fail(where, f"'{key}' points must be in time order.")
    return points


def _gradient(colours, style: dict, where: str) -> list[list]:
    """['a', 'b', 'c'] (evenly spaced) or [[0, 'a'], [0.3, 'b'], [1, 'c']]."""
    if all(isinstance(c, list) and len(c) == 2 for c in colours):
        return [[float(t), _colour(c, style, where)] for t, c in colours]
    n = len(colours)
    return [[i / (n - 1), _colour(c, style, where)] for i, c in enumerate(colours)]


def merge_layer(layer: dict, archetypes: dict, where: str) -> dict:
    base = {k: v for k, v in archetypes["_base"].items()}
    allowed = set(base) | LAYER_ONLY_KEYS
    name = layer.get("archetype")
    known = [k for k in archetypes if not k.startswith("_")]
    if name not in known:
        _fail(where, f"unknown archetype {name!r}{_suggest(str(name), known)}.", "Known archetypes: " + ", ".join(known) + ".")
    for key in layer:
        if key not in allowed:
            _fail(where, f"unknown setting '{key}'{_suggest(key, allowed)}.", "Allowed: " + ", ".join(sorted(allowed)) + ".")
    merged = dict(base)
    merged.update({k: v for k, v in archetypes[name].items() if not k.startswith("_")})
    # A layer that names its own colour doesn't inherit the archetype's random colour set.
    if "colour" in layer and "colour_pick" not in layer:
        merged["colour_pick"] = None
    # A layer that gives a count doesn't inherit the archetype's rate, and the other way round.
    if "count" in layer:
        merged.pop("rate_per_s", None)
    merged.update(layer)
    return merged


def expand_layer(index: int, layer: dict, kind: str, style: dict, archetypes: dict, cfg: dict) -> dict:
    where = f"layer {index + 1} ({layer.get('archetype', '?')})"
    L = merge_layer(layer, archetypes, where)
    node: dict = {}
    mat: dict = {}
    draw: dict = {}
    curves: dict = {}
    gradients: dict = {}

    # --- time and amount
    life_min, life_max = _pair(L["life_s"], where, "life_s")
    if life_min <= 0:
        _fail(where, "'life_s' must be above zero.")
    burstiness = float(L["burstiness"])
    if not 0 <= burstiness <= 1:
        _fail(where, "'burstiness' is 0 (steady stream) to 1 (all at once).")
    if L.get("rate_per_s") is not None:
        amount = max(1, math.ceil(float(L["rate_per_s"]) * life_max))
    else:
        amount = int(L["count"])
    if amount < 1:
        _fail(where, "'count' must be at least 1.")
    delay = float(L["delay_s"])
    if delay and kind != "one_shot":
        _fail(where, "'delay_s' only makes sense in a one_shot effect.")
    offset = _vec3(L["offset_m"], where, "offset_m")
    if any(offset):
        node["position"] = offset
    node.update(amount=amount, lifetime=life_max, explosiveness=burstiness, one_shot=(kind == "one_shot"),
                emitting=(kind != "one_shot"), fixed_fps=60, local_coords=bool(L["local"]),
                cast_shadow="@SHADOW_CASTING_SETTING_OFF")
    mat["lifetime_randomness"] = round(1.0 - life_min / life_max, 4)

    # --- where particles are born
    emit = L["emit"] or {"shape": "point"}
    for key in emit:
        if key not in EMIT_KEYS:
            _fail(where, f"unknown emit setting '{key}'{_suggest(key, EMIT_KEYS)}.")
    shape = emit.get("shape", "point")
    if shape not in EMIT_SHAPES:
        _fail(where, f"unknown emit shape '{shape}'{_suggest(str(shape), EMIT_SHAPES)}.", "Shapes: " + ", ".join(EMIT_SHAPES) + ".")
    emit_reach = 0.0
    if shape in ("sphere", "sphere_surface"):
        emit_reach = float(emit.get("radius_m", 0.3))
        mat["emission_shape"] = "@EMISSION_SHAPE_SPHERE" if shape == "sphere" else "@EMISSION_SHAPE_SPHERE_SURFACE"
        mat["emission_sphere_radius"] = emit_reach
    elif shape == "box":
        ext = _vec3(emit.get("extents_m", [0.5, 0.5, 0.5]), where, "emit.extents_m")
        emit_reach = math.sqrt(sum(v * v for v in ext))
        mat["emission_shape"] = "@EMISSION_SHAPE_BOX"
        mat["emission_box_extents"] = ext
    elif shape == "ring":
        emit_reach = float(emit.get("radius_m", 0.5))
        mat.update(emission_shape="@EMISSION_SHAPE_RING", emission_ring_axis=[0, 1, 0],
                   emission_ring_radius=emit_reach, emission_ring_inner_radius=float(emit.get("inner_radius_m", 0.0)),
                   emission_ring_height=float(emit.get("height_m", 0.0)))

    # --- motion
    direction = L["direction"]
    if isinstance(direction, str):
        if direction not in DIRECTIONS:
            _fail(where, f"unknown direction '{direction}'{_suggest(direction, DIRECTIONS)}.",
                  "Names: " + ", ".join(DIRECTIONS) + ". Or a vector [x, y, z].")
        vec, spread, flatness = DIRECTIONS[direction]
    else:
        vec, spread, flatness = _vec3(direction, where, "direction"), 20.0, 0.0
    if L["spread_deg"] is not None:
        spread = float(L["spread_deg"])
    speed_min, speed_max = _pair(L["speed_mps"], where, "speed_mps")
    radial_min, radial_max = _pair(L["radial_speed_mps"], where, "radial_speed_mps")
    drag_min, drag_max = _pair(L["drag"], where, "drag")
    gravity = L["gravity"]
    gravity = [0.0, -float(gravity), 0.0] if isinstance(gravity, (int, float)) else _vec3(gravity, where, "gravity")
    mat.update(direction=vec, spread=spread, flatness=flatness, initial_velocity_min=speed_min,
               initial_velocity_max=speed_max, gravity=gravity, damping_min=drag_min, damping_max=drag_max)
    if radial_min or radial_max:
        mat.update(radial_velocity_min=radial_min, radial_velocity_max=radial_max)
    spin_min, spin_max = _pair(L["spin_dps"], where, "spin_dps")
    if spin_min or spin_max:
        mat.update(angular_velocity_min=spin_min, angular_velocity_max=spin_max)
    if L["random_angle"]:
        mat.update(angle_min=-180.0, angle_max=180.0)
    turbulence = float(L["turbulence"])
    if turbulence > 0:
        mat.update(turbulence_enabled=True, turbulence_noise_strength=1.0, turbulence_noise_scale=4.0,
                   turbulence_influence_min=round(0.1 * turbulence, 4), turbulence_influence_max=round(0.3 * turbulence, 4))

    # --- size
    size_min, size_max = _pair(L["size_m"], where, "size_m")
    if size_min <= 0:
        _fail(where, "'size_m' must be above zero.")
    mat.update(scale_min=size_min, scale_max=size_max)
    curves["scale_curve"] = _curve(L["size_over_life"], style["size_curves"], where, "size_over_life")

    # --- colour
    opacity = float(L["opacity"])
    colour = L["colour"]
    if L["colour_pick"]:
        picks = [_colour(c, style, where) for c in L["colour_pick"]]
        # Constant steps: every particle draws one of the colours at random.
        gradients["color_initial_ramp"] = {"mode": "constant",
                                           "points": [[i / len(picks), c] for i, c in enumerate(picks)]}
        mat["color"] = _with_alpha("#ffffffff", opacity)
    elif isinstance(colour, list):
        if len(colour) < 2:
            _fail(where, "a colour list needs at least two colours (start and end of the particle's life).")
        gradients["color_ramp"] = {"mode": "linear", "points": _gradient(colour, style, where)}
        mat["color"] = _with_alpha("#ffffffff", opacity)
    else:
        mat["color"] = _with_alpha(_colour(colour, style, where), opacity)
    curves["alpha_curve"] = _curve(L["fade"], style["fades"], where, "fade")

    # --- how a particle is drawn
    sprite = L["sprite"]
    if sprite not in cfg["sprites"]:
        _fail(where, f"unknown sprite '{sprite}'{_suggest(str(sprite), cfg['sprites'])}.", "Sprites: " + ", ".join(cfg["sprites"]) + ".")
    if L["blend"] not in BLENDS:
        _fail(where, f"'blend' is 'mix' (covers what is behind) or 'add' (glows), got {L['blend']!r}.")
    align = L["align"]
    if align not in ALIGNS:
        _fail(where, f"unknown align '{align}'{_suggest(str(align), ALIGNS)}.", "Options: " + ", ".join(ALIGNS) + ".")
    draw.update(shading_mode="@SHADING_MODE_UNSHADED", transparency="@TRANSPARENCY_ALPHA",
                blend_mode=BLENDS[L["blend"]], cull_mode="@CULL_DISABLED", vertex_color_use_as_albedo=True,
                vertex_color_is_srgb=True, disable_receive_shadows=True)
    mesh = {"orientation": "@FACE_Z"}
    if align == "camera":
        draw.update(billboard_mode="@BILLBOARD_PARTICLES", billboard_keep_scale=True)
    elif align == "velocity":
        node["transform_align"] = "@TRANSFORM_ALIGN_Z_BILLBOARD_Y_TO_VELOCITY"
    else:
        mesh["orientation"] = "@FACE_Y"

    # --- the box Godot uses to decide whether the effect is on screen. Too small and the effect
    # disappears when the camera turns slightly away, so this is generous on purpose.
    g = math.sqrt(sum(v * v for v in gravity))
    reach = emit_reach + (speed_max + max(abs(radial_min), abs(radial_max))) * life_max + 0.5 * g * life_max ** 2 + size_max
    if not L["local"] and kind == "continuous":
        reach += 4.0  # world-space particles stay behind a moving emitter
    reach = round(min(reach, 80.0), 2)
    node["visibility_aabb"] = [-reach, -reach, -reach, 2 * reach, 2 * reach, 2 * reach]

    raw = L.get("raw") or {}
    for key in raw:
        if key not in ("node", "material", "draw"):
            _fail(where, f"'raw' takes 'node', 'material' and 'draw', not '{key}'.")
    node.update(raw.get("node", {}))
    mat.update(raw.get("material", {}))
    draw.update(raw.get("draw", {}))

    return {
        "name": L.get("name") or L["archetype"].capitalize(),
        "delay_s": delay,
        "node": node, "material": mat, "curves": curves, "gradients": gradients,
        "mesh": mesh, "draw": draw, "sprite": f"{cfg['sprites_dir']}/{sprite}.png",
        "_stats": {"amount": amount, "size_max": size_max, "ends_s": delay + life_max * (2.0 - burstiness),
                   "blend": L["blend"], "reach_m": reach},
    }


def expand(recipe: dict, style: dict, archetypes: dict, cfg: dict) -> tuple[dict, list[str]]:
    """Returns (engine spec for build_vfx.gd, warnings in plain words)."""
    effect_id = recipe.get("id", "")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", str(effect_id)):
        _fail("the recipe", f"'id' must be lowercase snake_case, got {effect_id!r}.")
    for key in recipe:
        if key not in EFFECT_KEYS:
            _fail("the recipe", f"unknown setting '{key}'{_suggest(key, EFFECT_KEYS)}.", "Allowed: " + ", ".join(sorted(EFFECT_KEYS)) + ".")
    kind = recipe.get("kind")
    if kind not in KINDS:
        _fail("the recipe", f"'kind' must be one of {KINDS}, got {kind!r}.")
    layers = recipe.get("layers")
    if not isinstance(layers, list) or not layers:
        _fail("the recipe", "'layers' must be a list with at least one layer.")
    preview = recipe.get("preview") or {}
    for key in preview:
        if key not in PREVIEW_KEYS:
            _fail("preview", f"unknown setting '{key}'{_suggest(key, PREVIEW_KEYS)}.")

    out_layers = [expand_layer(i, layer, kind, style, archetypes, cfg) for i, layer in enumerate(layers)]
    names: dict[str, int] = {}
    for layer in out_layers:  # node names must be unique under the root
        names[layer["name"]] = names.get(layer["name"], 0) + 1
        if names[layer["name"]] > 1:
            layer["name"] += str(names[layer["name"]])
    stats = [layer.pop("_stats") for layer in out_layers]
    duration = round(max(s["ends_s"] for s in stats), 3)
    particles = sum(s["amount"] for s in stats)
    reach = max(s["reach_m"] for s in stats)

    warnings = []
    budget = cfg["budget"]
    if particles > budget["max_particles"]:
        warnings.append(f"{particles} particles in total; the budget is {budget['max_particles']}. Fewer, larger particles usually read better.")
    big = sum(s["amount"] for s in stats if s["size_max"] >= budget["big_sprite_m"])
    if big > budget["max_big_sprites"]:
        warnings.append(f"{big} sprites of {budget['big_sprite_m']} m or more: large see-through sprites on top of each other cost frame rate.")
    if kind == "one_shot" and duration > budget["max_one_shot_s"]:
        warnings.append(f"lasts {duration} s; one-shot effects should be over within {budget['max_one_shot_s']} s.")
    if len(out_layers) == 1:
        warnings.append("only one layer; effects usually need two to four to not look cheap.")
    if len(out_layers) > 4:
        warnings.append(f"{len(out_layers)} layers; more than four usually turns to noise.")
    if all(s["blend"] == "add" for s in stats):
        warnings.append("every layer is additive; check the bright row of the strip, glows vanish against the sky.")

    spec = {
        "id": effect_id, "kind": kind, "duration_s": duration, "particles": particles,
        "reach_m": reach, "layers": out_layers,
        "preview": {
            "frame_m": float(preview.get("frame_m", max(2.0, min(reach * 1.2, 8.0)))),
            "height_m": float(preview.get("height_m", 0.0)),
            "motion_mps": _vec3(preview.get("motion_mps", [0, 0, 0]), "preview", "motion_mps"),
            "view": preview.get("view", "side"),
            "yaw_deg": float(preview.get("yaw_deg", 0.0)),
        },
    }
    if spec["preview"]["view"] not in ("side", "above"):
        _fail("preview", "'view' is 'side' or 'above'.")
    return spec, warnings
