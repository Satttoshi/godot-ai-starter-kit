"""Finish a Meshy prop for the game. Runs INSIDE Blender, headless (written for Blender 5.x).

blender -b --factory-startup --python blender_prop.py -- \
    --in model.glb --out final.glb --name oil_barrel --height 0.9 --tris 4000 --tex 1024 \
    --collision trimesh --thumbs DIR --report report.json

Steps: join meshes, apply transforms, trim to the triangle budget if over it, origin at bottom centre,
scale to height (metres; Blender Z = Godot Y), shrink textures, name the mesh node with Godot's collision
hint (-col / -convcol), export GLB, render a 2x2 review preview (front 3/4, back 3/4, side, top).
Exit 0 and FINISH_OK on success; FINISH_ERROR: <reason> and exit 3 on failure.
"""
import argparse
import glob
import json
import math
import os
import sys
import traceback

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

HINTS = {"trimesh": "-col", "convex": "-convcol", "none": ""}


def fail(msg):
    print("FINISH_ERROR: " + msg, flush=True)
    sys.exit(3)


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--height", type=float, required=True)
    ap.add_argument("--tris", type=int, required=True)
    ap.add_argument("--tex", type=int, default=1024)
    ap.add_argument("--collision", default="trimesh", choices=sorted(HINTS))
    ap.add_argument("--thumbs", required=True)
    ap.add_argument("--thumb-size", type=int, default=512)
    ap.add_argument("--report", required=True)
    return ap.parse_args(argv)


def tri_count(me):
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def filtered_kwargs(op, **kw):
    props = {p.identifier for p in op.get_rna_type().properties}
    return {k: v for k, v in kw.items() if k in props}


def shrink_textures(max_px, tmpdir, ob):
    report = []
    os.makedirs(tmpdir, exist_ok=True)
    used = {n.image for m in ob.data.materials if m and m.node_tree for n in m.node_tree.nodes
            if n.bl_idname == "ShaderNodeTexImage" and n.image}
    for img in list(used):
        if img.type != "IMAGE" or img.size[0] == 0:
            continue
        w, h = img.size
        entry = {"name": img.name, "from": [w, h], "to": [w, h]}
        if max(w, h) > max_px:
            s = max_px / max(w, h)
            nw, nh = max(1, round(w * s)), max(1, round(h * s))
            colorspace = img.colorspace_settings.name
            img.scale(nw, nh)
            p = os.path.join(tmpdir, f"tex_{len(report)}.png")
            img.filepath_raw = p
            img.file_format = "PNG"
            img.save()
            new = bpy.data.images.load(p)
            new.colorspace_settings.name = colorspace
            new.name = img.name + "_s"
            img.user_remap(new)
            bpy.data.images.remove(img)
            entry["to"] = [nw, nh]
        report.append(entry)
    return report


def islands(me):
    """Triangle counts of the connected parts, largest first (floating junk shows up as small parts)."""
    n = len(me.vertices)
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for e in me.edges:
        a, b = root(e.vertices[0]), root(e.vertices[1])
        if a != b:
            parent[a] = b
    me.calc_loop_triangles()
    counts = {}
    for t in me.loop_triangles:
        r = root(t.vertices[0])
        counts[r] = counts.get(r, 0) + 1
    return sorted(counts.values(), reverse=True)


def setup_render(size):
    sc = bpy.context.scene
    try:
        sc.render.engine = "BLENDER_EEVEE"
        sc.eevee.taa_render_samples = 16
    except Exception:
        sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x = sc.render.resolution_y = size
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "Standard"
    world = bpy.data.worlds.new("w")
    sc.world = world
    world.use_nodes = True
    nt = world.node_tree
    bg = nt.nodes.get("Background")
    bg.inputs[0].default_value = (0.55, 0.57, 0.6, 1)
    hdris = sorted(glob.glob(os.path.join(os.path.dirname(bpy.app.binary_path), "*", "datafiles",
                                          "studiolights", "world", "*.exr")))
    hdri = next((h for h in hdris if "interior" in os.path.basename(h).lower()), hdris[0] if hdris else None)
    if hdri:  # light with a room so gloss shows; the camera still sees plain grey
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(hdri)
        lit = nt.nodes.new("ShaderNodeBackground")
        nt.links.new(env.outputs["Color"], lit.inputs["Color"])
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(nt.nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"], mix.inputs[0])
        nt.links.new(lit.outputs[0], mix.inputs[1])
        nt.links.new(bg.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], nt.nodes.get("World Output").inputs["Surface"])
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy = 1.5 if hdri else 2.5
    sun.rotation_euler = (math.radians(50), math.radians(10), math.radians(30))
    sc.collection.objects.link(sun)
    return sc


def add_floor(radius):
    me = bpy.data.meshes.new("floor")
    r = radius * 4
    me.from_pydata([(-r, -r, 0), (r, -r, 0), (r, r, 0), (-r, r, 0)], [], [(0, 1, 2, 3)])
    ob = bpy.data.objects.new("floor", me)
    mat = bpy.data.materials.new("floor")
    mat.diffuse_color = (0.3, 0.3, 0.32, 1)
    me.materials.append(mat)
    ob.location.z = -0.0005 * radius
    bpy.context.scene.collection.objects.link(ob)


def render_views(sc, height, radius, outdir):
    cam_data = bpy.data.cameras.new("cam")
    cam = bpy.data.objects.new("cam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam
    fov = 2 * math.atan(cam_data.sensor_width / (2 * cam_data.lens))
    dist = radius / math.sin(fov / 2) * 1.05
    target = Vector((0, 0, height / 2))
    paths = []
    for name, az, el in [("front_34", 30, 25), ("back_34", 210, 25), ("side_level", 90, 2), ("top", 30, 75)]:
        a, e = math.radians(az), math.radians(el)
        # azimuth 0 = looking from -Y, which is the glTF/Godot front (+Z)
        cam.location = target + Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))) * dist
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        p = os.path.join(outdir, f"{name}.png")
        sc.render.filepath = p
        bpy.ops.render.render(write_still=True)
        paths.append(p)
    return paths


def make_grid(paths, out, size):
    tiles = []
    for p in paths:
        im = bpy.data.images.load(p)
        px = np.empty(im.size[0] * im.size[1] * 4, dtype=np.float32)
        im.pixels.foreach_get(px)
        tiles.append(px.reshape(im.size[1], im.size[0], 4))
    gap = 4
    W = size * 2 + gap
    grid = np.ones((W, W, 4), dtype=np.float32)
    grid[size + gap:, :size] = tiles[0]       # Blender rows go bottom-up: tiles 0,1 on top
    grid[size + gap:, size + gap:] = tiles[1]
    grid[:size, :size] = tiles[2]
    grid[:size, size + gap:] = tiles[3]
    img = bpy.data.images.new("grid", W, W, alpha=True)
    img.pixels.foreach_set(grid.ravel())
    img.filepath_raw = out
    img.file_format = "PNG"
    img.save()


def main():
    a = args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if not os.path.exists(a.inp):
        fail(f"input file not found: {a.inp}")
    try:
        bpy.ops.import_scene.gltf(filepath=a.inp)
    except Exception as e:
        fail(f"Blender could not read the model from Meshy ({e}). Download it again; if it stays broken, regenerate.")
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        fail("the file contains no mesh. Download it again or regenerate the model.")
    if any(o.type == "ARMATURE" for o in bpy.context.scene.objects):
        fail("this model has a skeleton: it is a character, not a prop. Use finish_character.py.")
    for o in meshes:
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
    for o in list(bpy.context.scene.objects):
        if o.type != "MESH":
            bpy.data.objects.remove(o, do_unlink=True)
    vl = bpy.context.view_layer
    for o in meshes:
        o.select_set(True)
    vl.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    ob = vl.objects.active
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    me = ob.data
    # glTF splits vertices at every UV seam and hard edge, so the mesh arrives as many loose pieces. Weld them
    # (UVs live on face corners, so seams survive) or the triangle trim below tears the model apart.
    bm = bmesh.new()
    bm.from_mesh(me)
    size = max(ob.dimensions) or 1.0
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=size * 1e-5)
    bm.to_mesh(me)
    bm.free()
    try:
        bpy.ops.object.shade_auto_smooth(angle=math.radians(40))
    except Exception:
        pass
    rep = {"tris_from_meshy": tri_count(me)}
    for _ in range(3):  # Meshy already makes the model near target_polycount; only trim if it is over
        cur = tri_count(me)
        if cur <= a.tris:
            break
        mod = ob.modifiers.new("decimate", "DECIMATE")
        mod.ratio = max(0.001, a.tris / cur * 0.98)
        mod.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=mod.name)
    bm = bmesh.new()  # the trim can leave loose vertices behind; they would throw off the measurements
    bm.from_mesh(me)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.to_mesh(me)
    bm.free()
    rep["tris"] = tri_count(me)
    rep["trimmed"] = rep["tris"] < rep["tris_from_meshy"]

    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lo, hi = co.min(0), co.max(0)
    raw_h = float(hi[2] - lo[2])
    if raw_h <= 1e-6:
        fail("the model is completely flat (zero height). Regenerate it.")
    rep["meshy_dimensions"] = (hi - lo).round(4).tolist()
    s = a.height / raw_h
    me.transform(Matrix.Scale(s, 4) @ Matrix.Translation((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])))
    me.update()
    ob.location = (0, 0, 0)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lo, hi = co.min(0), co.max(0)
    dims = hi - lo
    rep["dimensions_m"] = {"width": round(float(dims[0]), 4), "height": round(float(dims[2]), 4),
                           "depth": round(float(dims[1]), 4)}  # Godot axes: x, y, z
    parts = islands(me)
    total = max(1, sum(parts))
    rep["parts"] = {"count": len(parts), "largest_share": round(parts[0] / total, 3) if parts else 0,
                    "tiny_fragments": sum(1 for p in parts if p / total < 0.002)}
    rep["materials"] = len(me.materials)
    rep["textures"] = shrink_textures(a.tex, os.path.join(a.thumbs, "_tex"), ob)
    ob.name = me.name = a.name + HINTS[a.collision]  # Godot builds StaticBody3D + CollisionShape3D from the hint

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    op = bpy.ops.export_scene.gltf
    op(**filtered_kwargs(op, filepath=a.out, export_format="GLB", use_selection=True, export_yup=True,
                         export_apply=True, export_texcoords=True, export_normals=True,
                         export_materials="EXPORT", export_image_format="AUTO", export_animations=False,
                         export_cameras=False, export_lights=False, export_extras=False))
    if not os.path.exists(a.out):
        fail("Blender's GLB export produced no file.")
    rep["glb_bytes"] = os.path.getsize(a.out)

    radius = float(np.linalg.norm(dims)) / 2
    sc = setup_render(a.thumb_size)
    add_floor(radius)
    os.makedirs(a.thumbs, exist_ok=True)
    views = render_views(sc, float(dims[2]), radius, a.thumbs)
    make_grid(views, os.path.join(a.thumbs, "preview.png"), a.thumb_size)
    rep["preview"] = os.path.join(a.thumbs, "preview.png")
    with open(a.report, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    print("FINISH_OK", flush=True)


try:
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    fail("unexpected error in the Blender step (traceback above).")
