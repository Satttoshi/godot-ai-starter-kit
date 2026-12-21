## Writes the review stage scene (res://vfx/showcase.tscn): sky and light like the game,
## a ground, a 1.8 m figure, a camera at eye height and the script that plays the effects.
## Only needed once, or after this file changes.
## godot --headless --path <project> --script <this file> -- <res://vfx/showcase.tscn> <res://vfx/vfx_showcase.gd>
extends SceneTree


func _init() -> void:
	var args := OS.get_cmdline_user_args()
	var scene_path: String = args[0]
	var script: Script = load(args[1])
	if script == null:
		print("SHOWCASE_FAIL could not load %s" % args[1])
		quit(1)
		return

	var root := Node3D.new()
	root.name = "VfxShowcase"

	# A plain clear day. Match it to the game's own lighting once that exists (see also film_vfx.gd).
	var sky_material := ProceduralSkyMaterial.new()
	sky_material.sky_top_color = Color(0.25, 0.45, 0.8)
	sky_material.sky_horizon_color = Color(0.7, 0.8, 0.92)
	var sky := Sky.new()
	sky.sky_material = sky_material
	var environment := Environment.new()
	environment.background_mode = Environment.BG_SKY
	environment.sky = sky
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	environment.glow_enabled = true
	environment.glow_intensity = 0.5
	var world_environment := WorldEnvironment.new()
	world_environment.environment = environment
	_add(root, world_environment, "WorldEnvironment", true)

	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-50, -35, 0)
	sun.shadow_enabled = true
	_add(root, sun, "Sun")

	var ground := MeshInstance3D.new()
	var plane := PlaneMesh.new()
	plane.size = Vector2(60, 60)
	ground.mesh = plane
	ground.material_override = _flat(Color(0.6, 0.6, 0.58))
	_add(root, ground, "Ground")

	var figure := MeshInstance3D.new()
	var capsule := CapsuleMesh.new()
	capsule.height = 1.8
	capsule.radius = 0.25
	figure.mesh = capsule
	figure.material_override = _flat(Color(0.32, 0.34, 0.38))
	figure.position = Vector3(-1.3, 0.9, 0)
	_add(root, figure, "Figure")

	var camera := Camera3D.new()
	camera.fov = 75.0
	camera.position = Vector3(0, 1.6, 3.2)
	camera.rotation_degrees = Vector3(-14, 0, 0)
	camera.current = true
	_add(root, camera, "Camera")

	_add(root, Marker3D.new(), "Spot", true)

	var timer := Timer.new()
	timer.one_shot = false
	_add(root, timer, "ReplayTimer", true)

	var layer := CanvasLayer.new()
	_add(root, layer, "Hud")
	var caption := Label.new()
	caption.position = Vector2(16, 12)
	caption.add_theme_font_size_override("font_size", 18)
	caption.add_theme_color_override("font_outline_color", Color.BLACK)
	caption.add_theme_constant_override("outline_size", 5)
	layer.add_child(caption)
	caption.name = "Caption"
	caption.owner = root
	caption.unique_name_in_owner = true

	root.set_script(script)
	timer.timeout.connect(Callable(root, "_on_replay_timer_timeout"), CONNECT_PERSIST)

	var packed := PackedScene.new()
	var err := packed.pack(root)
	if err == OK:
		var uid := ResourceLoader.get_resource_uid(scene_path) if ResourceLoader.exists(scene_path) else ResourceUID.INVALID_ID
		if uid == ResourceUID.INVALID_ID:
			uid = ResourceUID.create_id()
		err = ResourceSaver.save(packed, scene_path)
		ResourceSaver.set_uid(scene_path, uid)
	if err != OK:
		print("SHOWCASE_FAIL could not save %s (error %d)" % [scene_path, err])
		quit(1)
		return
	print("SHOWCASE_OK %s" % JSON.stringify({"scene": scene_path}))
	root.free()
	quit(0)


func _add(root: Node, node: Node, node_name: String, unique: bool = false) -> void:
	root.add_child(node)
	node.name = node_name
	node.owner = root
	node.unique_name_in_owner = unique


func _flat(colour: Color) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = colour
	material.roughness = 1.0
	return material
