extends Node3D
## Root of a generated particle effect. Every child GPUParticles3D is one layer.
## The scenes in this folder are written by the make-vfx skill from a recipe
## (the .json next to each scene), so change the recipe rather than the scene
## if the change should survive a rebuild.

## Plays once and ends. Off means it keeps emitting for as long as it exists.
@export var one_shot: bool = true
## Seconds until the last particle of a one-shot effect is gone.
@export var duration: float = 1.0
## Start on its own when it enters the scene. A continuous effect always does.
@export var autoplay: bool = false
## Remove a one-shot effect from the scene once it has finished.
@export var free_when_done: bool = true

var _run: int = 0


func _ready() -> void:
	visibility_changed.connect(_on_visibility_changed)
	if autoplay or not one_shot:
		play()


## Starts the effect, from the beginning if it is already running.
func play() -> void:
	_run += 1
	var run := _run
	for child in get_children():
		var layer := child as GPUParticles3D
		if layer == null:
			continue
		var delay: float = layer.get_meta(&"delay_s", 0.0)
		if delay > 0.0:
			layer.emitting = false
			get_tree().create_timer(delay).timeout.connect(_start_layer.bind(layer, run))
		else:
			layer.restart()
	if one_shot and free_when_done:
		await get_tree().create_timer(duration + 0.1).timeout
		if run == _run:
			queue_free()


## Stops emitting. Particles already in the air live out their time.
func stop() -> void:
	_run += 1
	for child in get_children():
		var layer := child as GPUParticles3D
		if layer != null:
			layer.emitting = false


## Particles started while hidden never appear, so a continuous effect starts
## again when it (or the thing it belongs to) is shown.
func _on_visibility_changed() -> void:
	if not one_shot and is_visible_in_tree():
		play()


func _start_layer(layer: GPUParticles3D, run: int) -> void:
	if run == _run and is_instance_valid(layer):
		layer.restart()
