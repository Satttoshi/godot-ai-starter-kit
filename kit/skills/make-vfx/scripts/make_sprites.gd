## Draws the shared particle sprites: white shapes whose alpha is the picture.
## Effects tint them at runtime, so one small set serves every effect.
## godot --headless --path <project> --script <this file> -- res://vfx/sprites
extends SceneTree

const SIZE := 128


func _init() -> void:
	var args := OS.get_cmdline_user_args()
	var dir: String = args[0] if not args.is_empty() else "res://vfx/sprites"
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(dir))
	var shapes := {
		"soft_circle": _soft_circle,
		"circle": _circle,
		"ring": _ring,
		"star": _star,
		"streak": _streak,
		"smoke": _smoke,
		"square": _square,
	}
	for shape_name: String in shapes:
		var image := Image.create(SIZE, SIZE, false, Image.FORMAT_RGBA8)
		var alpha_at: Callable = shapes[shape_name]
		for y in SIZE:
			for x in SIZE:
				# Sprite space: -1..1 on both axes, y up.
				var p := Vector2((x + 0.5) / SIZE * 2.0 - 1.0, 1.0 - (y + 0.5) / SIZE * 2.0)
				var a: float = clampf(alpha_at.call(p), 0.0, 1.0)
				image.set_pixel(x, y, Color(1, 1, 1, a))
		var path := "%s/%s.png" % [dir, shape_name]
		var err := image.save_png(ProjectSettings.globalize_path(path))
		if err != OK:
			print("SPRITES_FAIL could not write %s (error %d)" % [path, err])
			quit(1)
			return
	print("SPRITES_OK %s" % JSON.stringify(shapes.keys()))
	quit(0)


## 1 inside `edge`, falling to 0 over one and a half pixels, for a clean outline.
func _hard(distance: float, edge: float) -> float:
	return 1.0 - smoothstep(edge - 3.0 / SIZE, edge, distance)


func _soft_circle(p: Vector2) -> float:
	var d := p.length()
	return pow(1.0 - smoothstep(0.0, 1.0, d), 1.6)


func _circle(p: Vector2) -> float:
	return _hard(p.length(), 0.92)


func _ring(p: Vector2) -> float:
	var d := absf(p.length() - 0.78)
	return pow(1.0 - smoothstep(0.0, 0.16, d), 1.5)


## Four-pointed twinkle: a bright core with thin arms.
func _star(p: Vector2) -> float:
	var ax := absf(p.x)
	var ay := absf(p.y)
	var arms := 1.0 - smoothstep(0.0, 1.0, pow(pow(ax, 0.45) + pow(ay, 0.45), 1.0 / 0.45))
	var core := pow(1.0 - smoothstep(0.0, 0.45, p.length()), 2.0)
	return maxf(pow(arms, 0.8) * 1.4, core)


## Tall and thin, for sparks and speed lines that point along their motion.
func _streak(p: Vector2) -> float:
	var across := 1.0 - smoothstep(0.0, 0.16, absf(p.x))
	var along := 1.0 - smoothstep(0.2, 1.0, absf(p.y))
	return pow(across, 1.5) * along


## A lumpy cloud: a few soft discs of different sizes, melted together. Deliberately lopsided:
## evenly spaced lumps read as a flower.
func _smoke(p: Vector2) -> float:
	var lumps := [
		[Vector2(-0.14, -0.06), 0.74], [Vector2(0.3, 0.12), 0.56],
		[Vector2(0.0, 0.34), 0.46], [Vector2(0.26, -0.3), 0.4],
	]
	var gap := 1.0
	for lump: Array in lumps:
		var centre: Vector2 = lump[0]
		var radius: float = lump[1]
		var d: float = (p - centre).length() / radius
		gap *= 1.0 - 0.8 * pow(1.0 - smoothstep(0.0, 1.0, d), 1.2)
	return (1.0 - gap) * (1.0 - smoothstep(0.7, 1.0, p.length()))


func _square(p: Vector2) -> float:
	return _hard(maxf(absf(p.x), absf(p.y)), 0.86)
