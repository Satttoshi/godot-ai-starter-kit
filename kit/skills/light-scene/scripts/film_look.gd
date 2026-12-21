## Photographs the game scene under one or more looks, from a fixed set of viewpoints.
## Writes one picture per look and view, a sheet per look, and a comparison sheet
## (columns: looks, rows: views) when there is more than one look.
## Needs a real window (headless Godot does not render).
## godot --path <project> --fixed-fps 60 --script <this file> -- <film.json>
## Prints FILM_OK {json} or FILM_FAIL <reason>.
extends SceneTree

var _opts: Dictionary
var _game: Node
var _camera: Camera3D
var _label: Label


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
	AudioServer.set_bus_mute(0, true)

	var scene: PackedScene = load(_opts["scene"])
	if scene == null:
		_fail("could not load %s" % _opts["scene"])
		return
	_game = scene.instantiate()
	root.add_child(_game)
	await process_frame
	await process_frame
	# The game is only a backdrop here: no input, no mouse grab, no HUD, nothing moves.
	paused = true
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	var shot_size := Vector2i(_opts["shot_px"][0], _opts["shot_px"][1])
	# The player's own options may have resized the window or made it fullscreen.
	root.mode = Window.MODE_WINDOWED
	root.size = shot_size
	root.position = Vector2i(40, 40)
	for node in _all_nodes(root):
		if node is CanvasLayer:
			(node as CanvasLayer).visible = false
		elif node is Control and node.get_parent() == _game:
			(node as Control).visible = false

	_camera = Camera3D.new()
	_camera.fov = _opts["fov_deg"]
	_camera.far = 4000.0
	_camera.physics_interpolation_mode = Node.PHYSICS_INTERPOLATION_MODE_OFF
	_camera.process_mode = Node.PROCESS_MODE_ALWAYS
	root.add_child(_camera)
	_camera.make_current()

	var layer := CanvasLayer.new()
	layer.layer = 100
	root.add_child(layer)
	_label = Label.new()
	_label.position = Vector2(12, 6)
	_label.add_theme_font_size_override("font_size", 30)
	_label.add_theme_color_override("font_color", Color.WHITE)
	_label.add_theme_color_override("font_outline_color", Color.BLACK)
	_label.add_theme_constant_override("outline_size", 8)
	layer.add_child(_label)

	var looks: Array = _opts["looks"]
	var views: Array = _opts["views"]
	var tile := Vector2i(_opts["sheet_tile_px"][0], _opts["sheet_tile_px"][1])
	var columns: int = mini(_opts["sheet_columns"], views.size())
	var rows := ceili(views.size() / float(columns))
	var compare: Image = null
	if looks.size() > 1:
		compare = Image.create(tile.x * looks.size(), tile.y * views.size(), false, Image.FORMAT_RGBA8)
	var sheets: Dictionary = {}
	var rig: Node = null

	for look_index in looks.size():
		var look: Dictionary = looks[look_index]
		# An empty scene path means: the game's lighting as it is in the scene right now.
		if look["scene"] != "":
			if rig != null:
				rig.free()
			for node in _all_nodes(_game):
				if node is WorldEnvironment or node is DirectionalLight3D:
					node.free()
			var rig_scene: PackedScene = ResourceLoader.load(look["scene"], "", ResourceLoader.CACHE_MODE_IGNORE)
			if rig_scene == null:
				_fail("could not load %s" % look["scene"])
				return
			rig = rig_scene.instantiate()
			_game.add_child(rig)
		var sun := _find_sun()
		for frame in int(_opts["settle_frames_look"]):
			await process_frame

		var sheet := Image.create(tile.x * columns, tile.y * rows, false, Image.FORMAT_RGBA8)
		sheet.fill(Color(0.1, 0.1, 0.1))
		DirAccess.make_dir_recursive_absolute(look["out_dir"])
		for view_index in views.size():
			var view: Dictionary = views[view_index]
			var problem := _aim(view, sun)
			if problem != "":
				_fail("view '%s': %s" % [view["name"], problem])
				return
			_label.text = "%s  ·  %s" % [look["id"], view["name"]]
			for frame in int(_opts["settle_frames_view"]):
				await process_frame
			await RenderingServer.frame_post_draw
			var shot := root.get_texture().get_image()
			shot.convert(Image.FORMAT_RGBA8)
			if shot.get_size() != shot_size:
				shot.resize(shot_size.x, shot_size.y, Image.INTERPOLATE_LANCZOS)
			shot.save_png("%s/%s.png" % [look["out_dir"], view["name"]])
			shot.resize(tile.x, tile.y, Image.INTERPOLATE_LANCZOS)
			var cell := Vector2i(view_index % columns, view_index / columns)
			sheet.blit_rect(shot, Rect2i(Vector2i.ZERO, tile), cell * tile)
			if compare != null:
				compare.blit_rect(shot, Rect2i(Vector2i.ZERO, tile), Vector2i(look_index, view_index) * tile)
		var sheet_path := "%s/sheet.png" % look["out_dir"]
		sheet.save_png(sheet_path)
		sheets[look["id"]] = sheet_path

	var result := {"sheets": sheets, "views": views.map(func(v: Dictionary) -> String: return v["name"])}
	if compare != null:
		compare.save_png(_opts["compare_out"])
		result["compare"] = _opts["compare_out"]
	print("FILM_OK %s" % JSON.stringify(result))
	quit(0)


## Puts the camera at the view's spot. Returns a problem in plain words, or "".
func _aim(view: Dictionary, sun: DirectionalLight3D) -> String:
	var from: Vector3
	if view.has("from"):
		from = _vector(view["from"])
	else:
		var at := _game.get_node_or_null(NodePath(String(view.get("node", "")))) as Node3D
		if at == null:
			return "the scene has no 3D node '%s' (was it renamed or removed?)" % view.get("node", "")
		from = at.global_position + _vector(view.get("offset", [0.0, 1.7, 0.0]))

	var target: Vector3
	if view.has("look_at"):
		target = _vector(view["look_at"])
	elif view.has("look_node"):
		var to := _game.get_node_or_null(NodePath(String(view["look_node"]))) as Node3D
		if to == null:
			return "the scene has no 3D node '%s' (was it renamed or removed?)" % view["look_node"]
		target = to.global_position + Vector3(0, 1.0, 0)
	elif view.has("look"):
		if sun == null:
			return "it looks towards the sun, but this look has no sun"
		var towards := sun.global_basis.z
		var flat := Vector3(towards.x, 0, towards.z).normalized()
		if view["look"] == "sun":
			# Look at the sun, but never steeper than a player would while running.
			target = from + flat * 100.0 + Vector3(0, minf(towards.y / maxf(Vector2(towards.x, towards.z).length(), 0.001), 0.45) * 100.0, 0)
		else:
			target = from - flat * 100.0 - Vector3(0, 6.0, 0)
	else:
		return "it needs look_at, look_node or look"
	if from.distance_to(target) < 0.01:
		return "camera and target are the same spot"
	_camera.look_at_from_position(from, target)
	_camera.reset_physics_interpolation()
	return ""


func _find_sun() -> DirectionalLight3D:
	for node in _all_nodes(_game):
		if node is DirectionalLight3D:
			return node
	return null


func _all_nodes(from: Node) -> Array[Node]:
	var found: Array[Node] = []
	var open: Array[Node] = [from]
	while not open.is_empty():
		var node: Node = open.pop_back()
		found.append(node)
		open.append_array(node.get_children())
	return found


func _vector(value: Variant) -> Vector3:
	return Vector3(value[0], value[1], value[2])


func _fail(reason: String) -> void:
	print("FILM_FAIL " + reason)
	quit(1)
