## Loads a model headless and prints its measurements as  CHECK_OK {json}.
## godot --headless --path <project> --script <this file> -- res://path/model.glb [--gltf]
## --gltf reads the file through Godot's glTF importer instead of load(): used while the editor owns the import
## cache, so nothing is imported (collision bodies are only built by a real import, so they aren't counted then).
## An animation library (.glb imported as AnimationLibrary) prints its animation names and track paths instead.
extends SceneTree


func _init() -> void:
	var args := OS.get_cmdline_user_args()
	if args.is_empty():
		print("CHECK_FAIL no path given")
		quit(1)
		return
	var path: String = args[0]
	var root: Node = null
	if args.size() > 1 and args[1] == "--gltf":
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
		if res is AnimationLibrary:
			_print_library(res)
			quit(0)
			return
		if res == null or not (res is PackedScene):
			print("CHECK_FAIL could not load " + path + " as a scene")
			quit(1)
			return
		root = res.instantiate()
	if root == null:
		print("CHECK_FAIL no scene could be built from " + path)
		quit(1)
		return
	var info := {"meshes": 0, "triangles": 0, "materials": 0, "has_aabb": false, "collision_shapes": [],
		"skeletons": [], "animations": [], "skinned_meshes": 0}
	var box := AABB()
	var stack: Array = [[root, Transform3D.IDENTITY]]
	while not stack.is_empty():
		var item: Array = stack.pop_back()
		var n: Node = item[0]
		var xf: Transform3D = item[1]
		if n is Node3D:
			xf = xf * (n as Node3D).transform
		if n is MeshInstance3D and (n as MeshInstance3D).mesh != null:
			var mi := n as MeshInstance3D
			info.meshes += 1
			if mi.skin != null or not mi.skeleton.is_empty():
				info.skinned_meshes += 1
			for s in mi.mesh.get_surface_count():
				var arrays := mi.mesh.surface_get_arrays(s)
				var idx = arrays[Mesh.ARRAY_INDEX]
				var verts = arrays[Mesh.ARRAY_VERTEX]
				info.triangles += (idx.size() if idx != null else verts.size()) / 3
				if mi.mesh.surface_get_material(s) != null or mi.get_surface_override_material(s) != null:
					info.materials += 1
			var b: AABB = xf * mi.mesh.get_aabb()
			box = b if not info.has_aabb else box.merge(b)
			info.has_aabb = true
		if n is Skeleton3D:
			var sk := n as Skeleton3D
			info.skeletons.append({"path": str(root.get_path_to(sk)), "bones": sk.get_bone_count(),
				"first_bones": _bone_names(sk, 6)})
		if n is AnimationPlayer:
			for a in (n as AnimationPlayer).get_animation_list():
				info.animations.append(str(a))
		if n is CollisionShape3D and (n as CollisionShape3D).shape != null and n.get_parent() is StaticBody3D:
			info.collision_shapes.append((n as CollisionShape3D).shape.get_class())
		for c in n.get_children():
			stack.append([c, xf])
	root.free()
	info["aabb_min"] = [box.position.x, box.position.y, box.position.z]
	info["aabb_size"] = [box.size.x, box.size.y, box.size.z]
	print("CHECK_OK " + JSON.stringify(info))
	quit(0)


func _bone_names(sk: Skeleton3D, count: int) -> Array:
	var out := []
	for i in mini(count, sk.get_bone_count()):
		out.append(sk.get_bone_name(i))
	return out


func _print_library(lib: AnimationLibrary) -> void:
	var anims := {}
	for a in lib.get_animation_list():
		var anim := lib.get_animation(a)
		var paths := []
		for t in mini(anim.get_track_count(), 3):
			paths.append(str(anim.track_get_path(t)))
		# How far the character travels over the clip (horizontally): ~0 means "in place",
		# more means the clip carries root motion that the game must handle or remove.
		var travel := 0.0
		var travel_track := ""
		for t in anim.get_track_count():
			if anim.track_get_type(t) != Animation.TYPE_POSITION_3D or anim.track_get_key_count(t) < 2:
				continue
			var p0: Vector3 = anim.track_get_key_value(t, 0)
			var p1: Vector3 = anim.track_get_key_value(t, anim.track_get_key_count(t) - 1)
			var dist := Vector2(p1.x - p0.x, p1.z - p0.z).length()
			if dist > travel:
				travel = dist
				travel_track = str(anim.track_get_path(t))
		anims[str(a)] = {"length": anim.length, "tracks": anim.get_track_count(), "loop": anim.loop_mode,
			"sample_paths": paths, "travel": travel, "travel_track": travel_track}
	print("CHECK_OK " + JSON.stringify({"library": true, "animations": anims}))
