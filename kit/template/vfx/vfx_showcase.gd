extends Node3D
## Review stage for the generated effects: one effect at a time, seen from the
## player's eye height, next to a 1.8 m figure. Run this scene on its own (F6).
## Left / Right: previous or next effect. Space: replay. B: dark background.

const MANIFEST := "res://vfx/manifest.json"

## Seconds of nothing between two plays of a one-shot effect.
@export var replay_pause: float = 0.8
## Sky colour for the dark view (B), where glows are easiest to judge.
@export var dark_colour: Color = Color(0.05, 0.055, 0.07)
## Ground colour for the dark view.
@export var dark_ground: Color = Color(0.13, 0.13, 0.15)
## Brightness of the sun in the dark view.
@export var dark_sun_energy: float = 0.35

var _ids: Array[String] = []
var _entries: Dictionary = {}
var _index: int = 0
var _effect: Node3D
var _dark: bool = false
var _day_ground: Color
var _day_sun_energy: float

@onready var _spot: Marker3D = %Spot
@onready var _caption: Label = %Caption
@onready var _replay_timer: Timer = %ReplayTimer
@onready var _environment: Environment = (%WorldEnvironment as WorldEnvironment).environment
@onready var _sun: DirectionalLight3D = $Sun
@onready var _ground_material: StandardMaterial3D = ($Ground as MeshInstance3D).material_override


func _ready() -> void:
	_day_ground = _ground_material.albedo_color
	_day_sun_energy = _sun.light_energy
	var manifest: Variant = JSON.parse_string(FileAccess.get_file_as_string(MANIFEST))
	if manifest is Dictionary:
		_entries = manifest.get("effects", {})
	for id: String in _entries:
		_ids.append(id)
	_ids.sort()
	if _ids.is_empty():
		_caption.text = "No effects yet. Build one with the make-vfx skill."
		return
	_show(0)


func _unhandled_key_input(event: InputEvent) -> void:
	if not event.is_pressed() or event.is_echo() or _ids.is_empty():
		return
	if event.is_action("ui_right"):
		_show(_index + 1)
	elif event.is_action("ui_left"):
		_show(_index - 1)
	elif event.is_action("ui_accept"):
		_show(_index)
	elif event is InputEventKey and (event as InputEventKey).keycode == KEY_B:
		_set_dark(not _dark)


func _set_dark(dark: bool) -> void:
	_dark = dark
	_environment.background_mode = Environment.BG_COLOR if dark else Environment.BG_SKY
	_environment.background_color = dark_colour
	_environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR if dark else Environment.AMBIENT_SOURCE_SKY
	_environment.ambient_light_color = Color(0.25, 0.26, 0.3)
	_ground_material.albedo_color = dark_ground if dark else _day_ground
	_sun.light_energy = dark_sun_energy if dark else _day_sun_energy


func _show(index: int) -> void:
	_index = posmod(index, _ids.size())
	_replay_timer.stop()
	if _effect != null:
		_effect.queue_free()
		_effect = null
	var id := _ids[_index]
	var entry: Dictionary = _entries[id]
	var scene: PackedScene = load(entry.get("scene", ""))
	_caption.text = "%d / %d   %s   [%s]\n%s\nLeft / Right: switch    Space: replay    B: dark background" % [
		_index + 1, _ids.size(), id, entry.get("status", "?"), entry.get("description", "")]
	if scene == null:
		_caption.text += "\nThe scene is missing: %s" % entry.get("scene", "")
		return
	_effect = scene.instantiate()
	_effect.set("free_when_done", false)
	_effect.position = _spot.position + Vector3.UP * float(entry.get("height_m", 0.0))
	_effect.rotation_degrees.y = float(entry.get("yaw_deg", 0.0))
	add_child(_effect)
	if _effect.get("one_shot"):
		_effect.call("play")
		_replay_timer.start(float(_effect.get("duration")) + replay_pause)


func _on_replay_timer_timeout() -> void:
	if _effect != null:
		_effect.call("play")
