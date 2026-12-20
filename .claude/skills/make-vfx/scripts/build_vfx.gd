## Builds one effect scene from an expanded recipe (see expand.py) and saves it.
## godot --headless --path <project> --script <this file> -- <spec.json> <res://vfx/id/id.tscn> <res://vfx/vfx_effect.gd>
## Prints BUILD_OK {json} or BUILD_FAIL <reason>.
extends SceneTree


func _init() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 3:
		_fail("expected: <spec.json> <scene path> <effect script>")
		return
	var spec: Variant = JSON.parse_string(FileAccess.get_file_as_string(args[0]))
	if not spec is Dictionary:
		_fail("could not read the spec file %s" % args[0])
		return
	var scene_path: String = args[1]
	var script: Script = load(args[2])
	if script == null:
		_fail("could not load the effect script %s" % args[2])
		return

	var root := Node3D.new()
	root.name = String(spec["id"]).to_pascal_case()
	root.set_script(script)
	var one_shot: bool = spec["kind"] == "one_shot"
	root.set("one_shot", one_shot)
	root.set("duration", float(spec["duration_s"]))
	if one_shot:
		# A one-shot effect is placed once and never moves; without this the engine would
		# slide it in from the world origin over the first physics tick.
		root.physics_interpolation_mode = Node.PHYSICS_INTERPOLATION_MODE_OFF
	else:
		# A continuous effect draws nothing when it inherits "off" from its parent (seen in
		# 4.7.2 under the game's stars and items, which switch interpolation off to spin).
		root.physics_interpolation_mode = Node.PHYSICS_INTERPOLATION_MODE_ON

	for layer: Dictionary in spec["layers"]:
		var error := _add_layer(root, layer)
		if error != "":
			_fail("layer '%s': %s" % [layer["name"], error])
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
	print("BUILD_OK %s" % JSON.stringify({"scene": scene_path, "layers": root.get_child_count()}))
	root.free()
	quit(0)


func _add_layer(root: Node3D, layer: Dictionary) -> String:
	var particles := GPUParticles3D.new()
	particles.name = layer["name"]
	root.add_child(particles)
	particles.owner = root

	var process := ParticleProcessMaterial.new()
	var error := _apply(process, layer["material"])
	if error != "":
		return error
	for prop: String in layer["curves"]:
		var curve := Curve.new()
		for point: Array in layer["curves"][prop]:
			curve.add_point(Vector2(point[0], point[1]))
		var curve_texture := CurveTexture.new()
		curve_texture.curve = curve
		if not prop in process:
			return "ParticleProcessMaterial has no curve '%s'" % prop
		process.set(prop, curve_texture)
	for prop: String in layer["gradients"]:
		var data: Dictionary = layer["gradients"][prop]
		var gradient := Gradient.new()
		var offsets := PackedFloat32Array()
		var colours := PackedColorArray()
		for point: Array in data["points"]:
			offsets.append(point[0])
			colours.append(Color.html(point[1]))
		gradient.offsets = offsets
		gradient.colors = colours
		if data.get("mode", "linear") == "constant":
			gradient.interpolation_mode = Gradient.GRADIENT_INTERPOLATE_CONSTANT
		var gradient_texture := GradientTexture1D.new()
		gradient_texture.gradient = gradient
		if not prop in process:
			return "ParticleProcessMaterial has no gradient '%s'" % prop
		process.set(prop, gradient_texture)
	particles.process_material = process

	var draw := StandardMaterial3D.new()
	error = _apply(draw, layer["draw"])
	if error != "":
		return error
	var sprite: Texture2D = load(layer["sprite"])
	if sprite == null:
		return "sprite %s is missing or not imported yet" % layer["sprite"]
	draw.albedo_texture = sprite
	var quad := QuadMesh.new()
	quad.size = Vector2.ONE
	error = _apply(quad, layer["mesh"])
	if error != "":
		return error
	quad.material = draw
	particles.draw_pass_1 = quad

	error = _apply(particles, layer["node"])
	if error != "":
		return error
	if float(layer.get("delay_s", 0.0)) > 0.0:
		particles.set_meta(&"delay_s", float(layer["delay_s"]))
	return ""


## Sets every property in `values` on `target`. Returns "" or what went wrong.
func _apply(target: Object, values: Dictionary) -> String:
	for prop: String in values:
		if not prop in target:
			return "%s has no property '%s'" % [target.get_class(), prop]
		var value: Variant = values[prop]
		var current: Variant = target.get(prop)
		if value is String and value.begins_with("@"):
			var constant: Variant = _constant(target.get_class(), value.substr(1))
			if constant == null:
				return "%s has no constant %s" % [target.get_class(), value.substr(1)]
			value = constant
		elif value is String and value.begins_with("#"):
			value = Color.html(value)
		elif value is Array and typeof(current) == TYPE_VECTOR3 and value.size() == 3:
			value = Vector3(value[0], value[1], value[2])
		elif value is Array and typeof(current) == TYPE_AABB and value.size() == 6:
			value = AABB(Vector3(value[0], value[1], value[2]), Vector3(value[3], value[4], value[5]))
		elif value is float and typeof(current) == TYPE_INT:
			value = int(value)
		elif value is Array:
			return "don't know how to turn %s into the value of '%s'" % [value, prop]
		target.set(prop, value)
	return ""


## Looks an engine constant up by name on a class or any class it extends.
func _constant(class_id: String, constant: String) -> Variant:
	var current := class_id
	while current != "":
		if ClassDB.class_has_integer_constant(current, constant):
			return ClassDB.class_get_integer_constant(current, constant)
		current = ClassDB.get_parent_class(current)
	return null


func _fail(reason: String) -> void:
	print("BUILD_FAIL " + reason)
	quit(1)
