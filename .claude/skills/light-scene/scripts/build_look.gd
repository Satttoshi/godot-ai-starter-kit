## Builds one lighting scene (sky, ambient light, fog, tone mapping and the sun) from an
## expanded look recipe (see expand.py) and saves it.
## godot --headless --path <project> --script <this file> -- <spec.json> <res://world/lighting/id.tscn>
## Prints BUILD_OK {json} or BUILD_FAIL <reason>.
extends SceneTree


func _init() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 2:
		_fail("expected: <spec.json> <scene path>")
		return
	var spec: Variant = JSON.parse_string(FileAccess.get_file_as_string(args[0]))
	if not spec is Dictionary:
		_fail("could not read the spec file %s" % args[0])
		return
	var scene_path: String = args[1]

	var sky_material: Material
	var error := ""
	var shader_path: String = spec.get("sky_shader", "")
	if shader_path != "":
		sky_material = ShaderMaterial.new()
		error = _apply_shader(sky_material, load(shader_path), spec["sky_material"])
	else:
		sky_material = ProceduralSkyMaterial.new()
		error = _apply(sky_material, spec["sky_material"])
	var sky := Sky.new()
	sky.sky_material = sky_material
	var environment := Environment.new()
	environment.background_mode = Environment.BG_SKY
	environment.sky = sky
	if error == "":
		error = _apply(environment, spec["environment"])

	var root := Node3D.new()
	root.name = "Lighting"
	var world_environment := WorldEnvironment.new()
	world_environment.name = "WorldEnvironment"
	world_environment.environment = environment
	root.add_child(world_environment)
	world_environment.owner = root
	var sun := DirectionalLight3D.new()
	sun.name = "Sun"
	var turn: Array = spec["sun_rotation_deg"]
	sun.rotation_degrees = Vector3(turn[0], turn[1], turn[2])
	if error == "":
		error = _apply(sun, spec["sun"])
	root.add_child(sun)
	sun.owner = root
	if error != "":
		_fail(error)
		return

	var packed := PackedScene.new()
	var err := packed.pack(root)
	if err != OK:
		_fail("could not pack the scene (error %d)" % err)
		return
	# Keep the scene's identity across rebuilds, so scenes that use it keep their reference.
	var uid := ResourceLoader.get_resource_uid(scene_path) if ResourceLoader.exists(scene_path) else ResourceUID.INVALID_ID
	if uid == ResourceUID.INVALID_ID:
		uid = ResourceUID.create_id()
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(scene_path.get_base_dir()))
	err = ResourceSaver.save(packed, scene_path)
	if err != OK:
		_fail("could not save %s (error %d)" % [scene_path, err])
		return
	ResourceSaver.set_uid(scene_path, uid)
	var towards_sun := sun.basis.z
	print("BUILD_OK %s" % JSON.stringify({
		"scene": scene_path,
		"towards_sun": [snappedf(towards_sun.x, 0.01), snappedf(towards_sun.y, 0.01), snappedf(towards_sun.z, 0.01)],
	}))
	root.free()
	quit(0)


## Sets every entry of `values` on `target`. Colours arrive as "#rrggbb".
func _apply(target: Object, values: Dictionary) -> String:
	for key: String in values:
		if not key in target:
			return "%s has no property '%s'" % [target.get_class(), key]
		var value: Variant = values[key]
		var current: Variant = target.get(key)
		if current is Color and value is String:
			value = Color.html(value)
		elif current is int and value is float:
			value = int(value)
		elif current is Vector3 and value is Array:
			value = Vector3(value[0], value[1], value[2])
		elif typeof(current) != typeof(value) and not (current is float and value is int):
			return "%s.%s expects %s, got %s" % [target.get_class(), key, type_string(typeof(current)), value]
		target.set(key, value)
	return ""


## Sets every entry of `values` as a parameter of a sky shader. Colours arrive as "#rrggbb".
func _apply_shader(material: ShaderMaterial, shader: Shader, values: Dictionary) -> String:
	if shader == null:
		return "could not load the sky shader"
	material.shader = shader
	var known := {}
	for uniform: Dictionary in shader.get_shader_uniform_list():
		known[uniform["name"]] = uniform["type"]
	for key: String in values:
		if not known.has(key):
			return "the sky shader has no parameter '%s'" % key
		var value: Variant = values[key]
		if known[key] == TYPE_COLOR and value is String:
			value = Color.html(value)
		material.set_shader_parameter(key, value)
	return ""


func _fail(reason: String) -> void:
	print("BUILD_FAIL " + reason)
	quit(1)
