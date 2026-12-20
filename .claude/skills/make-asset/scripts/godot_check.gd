## Loads an imported prop scene headless and prints its measurements.
## godot --headless --path <project> --script <this file> -- res://assets/props/x/x.glb
extends SceneTree


func _init() -> void:
	var args := OS.get_cmdline_user_args()
	if args.is_empty():
		printerr("CHECK_FAIL no path given")
		quit(1)
		return
	var path: String = args[0]
	var root: Node = null
	if args.size() > 1 and args[1] == "--gltf":
		# Read-only check through Godot's glTF importer, used while the editor owns the import cache.
		var doc := GLTFDocument.new()
		var state := GLTFState.new()
		var err := doc.append_from_file(ProjectSettings.globalize_path(path), state)
		if err != OK:
			print("CHECK_FAIL Godot's glTF importer rejected the file (error %d)" % err)
			quit(1)
			return
		root = doc.generate_scene(state)
	else:
		var res = load(path)
		if res == null or not (res is PackedScene):
			print("CHECK_FAIL could not load " + path + " as a scene")
			quit(1)
			return
		root = res.instantiate()
	if root == null:
		print("CHECK_FAIL no scene could be built from " + path)
		quit(1)
		return
	var info := {"meshes": 0, "triangles": 0, "materials": 0, "has_aabb": false, "collision_shapes": []}
	var box := AABB()
	var stack: Array = [[root, Transform3D.IDENTITY]]
	while not stack.is_empty():
		var item: Array = stack.pop_back()
		var n: Node = item[0]
		var xf: Transform3D = item[1]
		if n is Node3D:
			xf = xf * (n as Node3D).transform
		if n is MeshInstance3D and (n as MeshInstance3D).mesh != null:
			var mesh: Mesh = (n as MeshInstance3D).mesh
			info.meshes += 1
			for s in mesh.get_surface_count():
				var arrays := mesh.surface_get_arrays(s)
				var idx = arrays[Mesh.ARRAY_INDEX]
				var verts = arrays[Mesh.ARRAY_VERTEX]
				info.triangles += (idx.size() if idx != null else verts.size()) / 3
				if mesh.surface_get_material(s) != null:
					info.materials += 1
			var b: AABB = xf * mesh.get_aabb()
			box = b if not info.has_aabb else box.merge(b)
			info.has_aabb = true
		if n is CollisionShape3D and (n as CollisionShape3D).shape != null and n.get_parent() is StaticBody3D:
			info.collision_shapes.append((n as CollisionShape3D).shape.get_class())
		for c in n.get_children():
			stack.append([c, xf])
	root.free()
	info["aabb_min"] = [box.position.x, box.position.y, box.position.z]
	info["aabb_size"] = [box.size.x, box.size.y, box.size.z]
	print("CHECK_OK " + JSON.stringify(info))
	quit(0)
