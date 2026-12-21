## Films one effect into a strip of stills: columns are moments in time, the top row is a
## dark stage, the bottom row is lit like the game (bright sky, grey ground). The grey
## figure is 1.8 m tall, for scale. Needs a real window (headless Godot does not render).
## godot --path <project> --fixed-fps 60 --script <this file> -- <film.json>
## Prints FILM_OK {json} or FILM_FAIL <reason>.
extends SceneTree

const FIGURE_HEIGHT := 1.8
const WARM_UP_FRAMES := 20

var _opts: Dictionary


func _initialize() -> void:
	_run()


func _run() -> void:
	var args := OS.get_cmdline_user_args()
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(args[0])) if not args.is_empty() else null
	if not parsed is Dictionary:
		_fail("could not read the film settings")
		return
	_opts = parsed
	await process_frame
	# This run loads the game's autoloads. It must never write the player's save file.
	var save := root.get_node_or_null("SaveSystem")
	if save != null:
		save.queue_free()
	auto_accept_quit = true

	var scene: PackedScene = load(_opts["scene"])
	if scene == null:
		_fail("could not load %s" % _opts["scene"])
		return
	var fps: float = _opts["fps"]
	var tile: int = _opts["tile_px"]
	var times: Array = _opts["times_s"]
	var motion := Vector3(_opts["motion_mps"][0], _opts["motion_mps"][1], _opts["motion_mps"][2])
	var start := Vector3(0, _opts["height_m"], 0)

	var stages: Array[Dictionary] = [_make_stage(false, tile), _make_stage(true, tile)]

	# The first use of a material can cost a few frames of shader work. Spend them on a
	# throwaway copy, so the filmed copy starts clean.
	var warm_ups: Array[Node] = []
	for stage in stages:
		warm_ups.append(_spawn(scene, stage, start))
	for frame in WARM_UP_FRAMES:
		await process_frame
	for node in warm_ups:
		node.free()
	await process_frame

	var effects: Array[Node3D] = []
	for stage in stages:
		effects.append(_spawn(scene, stage, start))

	var capture_frames: Array[int] = []
	for t: float in times:
		capture_frames.append(maxi(1, roundi(t * fps)))
	var strip := Image.create(tile * times.size(), tile * stages.size(), false, Image.FORMAT_RGBA8)
	var column := 0
	for frame in range(1, capture_frames[-1] + 1):
		# A moving emitter is followed by the camera and the figure, as if the player carried it:
		# the effect stays in the middle of the tile and what it leaves behind streams away.
		for effect in effects:
			effect.position = start + motion * (frame / fps)
		for stage in stages:
			(stage["rig"] as Node3D).position = motion * (frame / fps)
		if frame == capture_frames[column]:
			for stage in stages:
				(stage["label"] as Label).text = "%.2f s" % (frame / fps)
			await RenderingServer.frame_post_draw
			for row in stages.size():
				var shot: Image = (stages[row]["viewport"] as SubViewport).get_texture().get_image()
				shot.convert(Image.FORMAT_RGBA8)
				strip.blit_rect(shot, Rect2i(0, 0, tile, tile), Vector2i(column * tile, row * tile))
			column += 1
			if column >= capture_frames.size():
				break
		await process_frame

	var err := strip.save_png(_opts["out"])
	if err != OK:
		_fail("could not write %s (error %d)" % [_opts["out"], err])
		return
	print("FILM_OK %s" % JSON.stringify({"strip": _opts["out"], "columns": times.size()}))
	quit(0)


func _spawn(scene: PackedScene, stage: Dictionary, at: Vector3) -> Node3D:
	var effect: Node3D = scene.instantiate()
	effect.set("free_when_done", false)
	effect.position = at
	effect.rotation_degrees.y = _opts["yaw_deg"]
	var index := 0
	for child in effect.get_children():
		var layer := child as GPUParticles3D
		if layer != null:
			# Same particles every run, so two strips of the same recipe can be compared.
			layer.use_fixed_seed = true
			layer.seed = 1000 + index
			index += 1
	(stage["viewport"] as SubViewport).add_child(effect)
	if effect.get("one_shot"):
		effect.call("play")
	return effect


func _make_stage(bright: bool, tile: int) -> Dictionary:
	var viewport := SubViewport.new()
	viewport.size = Vector2i(tile, tile)
	viewport.own_world_3d = true
	viewport.msaa_3d = Viewport.MSAA_4X
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	root.add_child(viewport)

	# A plain clear day. Match tone mapping and glow to the game's own lighting once that exists.
	var environment := Environment.new()
	environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	environment.glow_enabled = true
	environment.glow_intensity = 0.5
	if bright:
		var sky_material := ProceduralSkyMaterial.new()
		sky_material.sky_top_color = Color(0.25, 0.45, 0.8)
		sky_material.sky_horizon_color = Color(0.7, 0.8, 0.92)
		var sky := Sky.new()
		sky.sky_material = sky_material
		environment.background_mode = Environment.BG_SKY
		environment.sky = sky
		environment.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	else:
		environment.background_mode = Environment.BG_COLOR
		environment.background_color = Color(0.05, 0.055, 0.07)
		environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
		environment.ambient_light_color = Color(0.25, 0.26, 0.3)
	var world_environment := WorldEnvironment.new()
	world_environment.environment = environment
	viewport.add_child(world_environment)

	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-50, -35, 0)
	sun.light_energy = 1.0 if bright else 0.35
	viewport.add_child(sun)

	var frame_m: float = _opts["frame_m"]
	var ground := MeshInstance3D.new()
	var plane := PlaneMesh.new()
	plane.size = Vector2(200, 200)
	ground.mesh = plane
	ground.material_override = _flat(Color(0.6, 0.6, 0.58) if bright else Color(0.13, 0.13, 0.15))
	viewport.add_child(ground)

	var rig := Node3D.new()
	viewport.add_child(rig)

	var figure := MeshInstance3D.new()
	var capsule := CapsuleMesh.new()
	capsule.height = FIGURE_HEIGHT
	capsule.radius = 0.25
	figure.mesh = capsule
	figure.material_override = _flat(Color(0.32, 0.34, 0.38) if bright else Color(0.3, 0.31, 0.35))
	rig.add_child(figure)

	var camera := Camera3D.new()
	rig.add_child(camera)
	if _opts["view"] == "above":
		# Roughly what the player sees looking down at their own feet.
		camera.fov = 75.0
		camera.position = Vector3(0, 1.7, 1.3)
		camera.look_at(Vector3(0, _opts["height_m"], 0))
		figure.position = Vector3(-1.6, FIGURE_HEIGHT * 0.5, -1.2)
	else:
		camera.fov = 40.0
		var target := Vector3(0, maxf(frame_m * 0.45, float(_opts["height_m"])), 0)
		var distance := (frame_m * 0.5) / tan(deg_to_rad(camera.fov * 0.5))
		camera.position = target + Vector3(0, frame_m * 0.06, distance)
		camera.look_at(target)
		figure.position = Vector3(-frame_m * 0.36, FIGURE_HEIGHT * 0.5, 0)
	camera.current = true

	var label := Label.new()
	label.position = Vector2(8, 4)
	label.add_theme_font_size_override("font_size", 18)
	label.add_theme_color_override("font_color", Color.WHITE)
	label.add_theme_color_override("font_outline_color", Color.BLACK)
	label.add_theme_constant_override("outline_size", 5)
	viewport.add_child(label)
	return {"viewport": viewport, "label": label, "rig": rig}


func _flat(colour: Color) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = colour
	material.roughness = 1.0
	return material


func _fail(reason: String) -> void:
	print("FILM_FAIL " + reason)
	quit(1)
