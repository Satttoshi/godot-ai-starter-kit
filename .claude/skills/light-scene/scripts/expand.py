"""Look recipe -> exact Godot properties. All the meaning of the recipe settings lives here.

A recipe has five sections (sun, sky, shade, haze, camera) plus `raw`. Anything left out
takes the value of a plain clear day (DEFAULTS), which is how the game looked before this
skill existed.
"""
from __future__ import annotations

import difflib
import math
import re

from common import PipelineError

DEFAULTS = {
    "sun": {"height_deg": 48, "compass_deg": 202, "colour": "#fdf5e2", "strength": 1.083,
            "shadow": "crisp", "shadow_reach_m": 100},
    "sky": {"top": "#4073cc", "horizon": "#b3cceb", "ground": "#596b8c", "ground_horizon": None,
            "brightness": 1.0, "stars": 0.0, "milky_way": 0.0, "moon": 0.0},
    "shade": {"colour": "#fff0db", "strength": 1.1, "from_sky": 0.35},
    "haze": {"colour": "#bdd6f2", "density": 0.004, "on_sky": 0.2, "sun_glow": 0.0, "far_tint": 0.0,
             "mist_below_m": 0.0, "mist_density": 0.0},
    "camera": {"exposure": 1.0, "tonemap": "filmic", "white": 1.0, "glow": 0.5, "glow_threshold": 1.0,
               "bloom": 0.0, "contact_shadows": 1.0, "saturation": 1.0, "contrast": 1.0, "brightness": 1.0},
}
TONEMAPS = {"linear": 0, "reinhard": 1, "filmic": 2, "aces": 3, "agx": 4}
SHADOWS = ("crisp", "soft", "none")
RAW_TARGETS = ("environment", "sun", "sky_material")
NIGHT_SKY_SHADER = "res://world/lighting/night_sky.gdshader"
TOP_KEYS = ("id", "description", *DEFAULTS, "raw")
# How far the player has to see clearly. Adjust to the game.
SIGHT_M = 100.0


def _suggest(word: str, options) -> str:
    close = difflib.get_close_matches(word, list(options), n=1)
    return f" Did you mean '{close[0]}'?" if close else ""


def _colour(value, where: str) -> str:
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return value.lower()
    raise PipelineError(f"{where} is not a colour: {value!r}.", "Write it as hex, like \"#ffd9a0\".")


def _number(value, where: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PipelineError(f"{where} must be a number, not {value!r}.")
    if not low <= value <= high:
        raise PipelineError(f"{where} is {value}, outside {low} to {high}.")
    return float(value)


def expand(recipe: dict) -> tuple[dict, list[str]]:
    for key in recipe:
        if key not in TOP_KEYS:
            raise PipelineError(f"Unknown section '{key}' in the recipe." + _suggest(key, TOP_KEYS),
                                "Sections are: " + ", ".join(DEFAULTS) + ", raw.")
    look_id = recipe.get("id", "")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", look_id):
        raise PipelineError(f"The id {look_id!r} is not lowercase snake_case.", "Use something like golden_hour.")

    s: dict[str, dict] = {}
    for section, defaults in DEFAULTS.items():
        given = recipe.get(section, {})
        if not isinstance(given, dict):
            raise PipelineError(f"'{section}' must be a group of settings in braces.")
        for key in given:
            if key not in defaults:
                raise PipelineError(f"Unknown setting '{section}.{key}'." + _suggest(key, defaults),
                                    f"'{section}' has: " + ", ".join(defaults) + ".")
        s[section] = {**defaults, **given}

    sun, sky, shade, haze, cam = s["sun"], s["sky"], s["shade"], s["haze"], s["camera"]
    warnings: list[str] = []

    # --- sun -----------------------------------------------------------------------------
    height = _number(sun["height_deg"], "sun.height_deg", -10, 90)
    compass = _number(sun["compass_deg"], "sun.compass_deg", -360, 360)
    strength = _number(sun["strength"], "sun.strength", 0, 8)
    if sun["shadow"] not in SHADOWS:
        raise PipelineError(f"sun.shadow is {sun['shadow']!r}." + _suggest(str(sun["shadow"]), SHADOWS),
                            "Use crisp, soft or none.")
    sun_props = {
        "light_color": _colour(sun["colour"], "sun.colour"),
        "light_energy": strength,
        "shadow_enabled": sun["shadow"] != "none",
        "light_angular_distance": 1.5 if sun["shadow"] == "soft" else 0.0,
        "shadow_blur": 2.0 if sun["shadow"] == "soft" else 1.0,
        "directional_shadow_max_distance": _number(sun["shadow_reach_m"], "sun.shadow_reach_m", 10, 1000),
    }
    # A DirectionalLight3D shines along its -Z. Compass 0 means the sun stands in -Z, 90 in +X.
    sun_rotation = [-height, 180.0 - compass, 0.0]

    # --- sky -----------------------------------------------------------------------------
    horizon = _colour(sky["horizon"], "sky.horizon")
    brightness = _number(sky["brightness"], "sky.brightness", 0, 8)
    sky_props = {
        "sky_top_color": _colour(sky["top"], "sky.top"),
        "sky_horizon_color": horizon,
        "ground_bottom_color": _colour(sky["ground"], "sky.ground"),
        "ground_horizon_color": horizon if sky["ground_horizon"] is None
        else _colour(sky["ground_horizon"], "sky.ground_horizon"),
        "sky_energy_multiplier": brightness,
        "ground_energy_multiplier": brightness,
    }
    # Stars, Milky Way and a moon disc need the night sky shader instead of ProceduralSkyMaterial.
    night = {key: _number(sky[key], f"sky.{key}", 0, 3) for key in ("stars", "milky_way", "moon")}
    sky_shader = NIGHT_SKY_SHADER if any(night.values()) else ""
    if sky_shader:
        sky_props.update(night)

    # --- shade (ambient light: what fills the shadows) ------------------------------------
    shade_strength = _number(shade["strength"], "shade.strength", 0, 8)
    env = {
        "ambient_light_source": 3,   # sky, mixed with the colour below
        "reflected_light_source": 2,  # sky
        "ambient_light_color": _colour(shade["colour"], "shade.colour"),
        "ambient_light_energy": shade_strength,
        "ambient_light_sky_contribution": _number(shade["from_sky"], "shade.from_sky", 0, 1),
    }

    # --- haze (fog) ----------------------------------------------------------------------
    density = _number(haze["density"], "haze.density", 0, 1)
    mist = _number(haze["mist_density"], "haze.mist_density", 0, 16)
    env.update({
        "fog_enabled": density > 0 or mist > 0,
        "fog_light_color": _colour(haze["colour"], "haze.colour"),
        "fog_density": density,
        "fog_sky_affect": _number(haze["on_sky"], "haze.on_sky", 0, 1),
        "fog_sun_scatter": _number(haze["sun_glow"], "haze.sun_glow", 0, 4),
        "fog_aerial_perspective": _number(haze["far_tint"], "haze.far_tint", 0, 1),
        "fog_height": _number(haze["mist_below_m"], "haze.mist_below_m", -1000, 1000),
        "fog_height_density": mist,
    })

    # --- camera (how the picture is developed) -------------------------------------------
    if cam["tonemap"] not in TONEMAPS:
        raise PipelineError(f"camera.tonemap is {cam['tonemap']!r}." + _suggest(str(cam["tonemap"]), TONEMAPS),
                            "Use one of: " + ", ".join(TONEMAPS) + ".")
    glow = _number(cam["glow"], "camera.glow", 0, 8)
    contact = _number(cam["contact_shadows"], "camera.contact_shadows", 0, 16)
    saturation = _number(cam["saturation"], "camera.saturation", 0, 4)
    contrast = _number(cam["contrast"], "camera.contrast", 0, 4)
    cam_brightness = _number(cam["brightness"], "camera.brightness", 0, 4)
    exposure = _number(cam["exposure"], "camera.exposure", 0.05, 8)
    env.update({
        "tonemap_mode": TONEMAPS[cam["tonemap"]],
        "tonemap_exposure": exposure,
        "tonemap_white": _number(cam["white"], "camera.white", 0.1, 16),
        "glow_enabled": glow > 0,
        "glow_intensity": glow,
        "glow_hdr_threshold": _number(cam["glow_threshold"], "camera.glow_threshold", 0, 4),
        "glow_bloom": _number(cam["bloom"], "camera.bloom", 0, 1),
        "ssao_enabled": contact > 0,
        "ssao_intensity": contact,
        "adjustment_enabled": (saturation, contrast, cam_brightness) != (1.0, 1.0, 1.0),
        "adjustment_saturation": saturation,
        "adjustment_contrast": contrast,
        "adjustment_brightness": cam_brightness,
    })

    # --- raw escape hatch ----------------------------------------------------------------
    raw = recipe.get("raw", {})
    for target, props in raw.items():
        if target not in RAW_TARGETS:
            raise PipelineError(f"Unknown raw target '{target}'." + _suggest(target, RAW_TARGETS),
                                "raw has: " + ", ".join(RAW_TARGETS) + ".")
        {"environment": env, "sun": sun_props, "sky_material": sky_props}[target].update(props)

    # --- sanity checks: the player must read edges and distances --
    seen = math.exp(-density * SIGHT_M)
    if seen < 0.45:
        warnings.append(f"haze.density {density}: something {SIGHT_M:.0f} m away keeps only {seen:.0%} of its "
                        "colour. Distant goals may be hard to make out.")
    if 0 <= height < 8 and sun_props["shadow_enabled"]:
        warnings.append(f"sun.height_deg {height:g}: shadows are very long, so most of the level lies in shade "
                        "and looks flat. Check the views that look across open ground.")
    if height < 0 and strength > 0.05:
        warnings.append("sun.height_deg is below the horizon but the sun still shines (from below). "
                        "For night, keep it above 15 and make it a weak blue 'moon'.")
    if shade_strength < 0.35:
        warnings.append(f"shade.strength {shade_strength:g}: shadows go nearly black, so ledges in shade "
                        "disappear. Jumps there become guesswork.")
    if strength * exposure > 2.2:
        warnings.append(f"sun.strength x camera.exposure is {strength * exposure:.2f}: lit ground will burn "
                        "out to white. Check the 'sun_behind' view.")
    if glow > 1.2:
        warnings.append(f"camera.glow {glow:g}: bright surfaces will bleed over everything next to them.")
    if saturation > 1.3 or contrast > 1.3:
        warnings.append("camera.saturation or contrast above 1.3 looks garish quickly and crushes shadow detail.")

    spec = {"id": look_id, "description": recipe.get("description", ""), "sun": sun_props,
            "sun_rotation_deg": sun_rotation, "sky_material": sky_props, "sky_shader": sky_shader, "environment": env}
    return spec, warnings
