"""Stage 3 (runs INSIDE Blender, headless). Written for Blender 5.3.

blender -b --factory-startup --python blender_finish.py -- \
    --in raw.glb --out final.glb --thumbs DIR --height 0.45 --tris 4000 --tex 1024 --report report.json

Steps: join meshes, make the game model (see below), origin at bottom centre, scale to
height (metres, Blender Z = Godot Y), shrink textures, export GLB, render 4
review views plus a 2x2 preview.png, and write measurements to report.json.

The input is normally a full-detail "master" (hundreds of thousands of triangles). The game
model is a simplified copy with fresh UVs; colour, roughness, metal, occlusion and (optionally)
surface bumps are transferred onto it from the master by ray casting. An input that is already
near the budget (an old raw model) is only trimmed and keeps its own textures.
Exit code 0 on success; on failure prints 'FINISH_ERROR: <reason>' and exits 3.
"""
import argparse
import glob
import json
import math
import os
import sys
import traceback

import bpy
import numpy as np
from mathutils import Matrix, Vector


def fail(msg):
    print("FINISH_ERROR: " + msg, flush=True)
    sys.exit(3)


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--thumbs", required=True)
    ap.add_argument("--height", type=float, required=True)
    ap.add_argument("--tris", type=int, required=True)
    ap.add_argument("--tex", type=int, default=1024)
    ap.add_argument("--thumb-size", type=int, default=768)
    ap.add_argument("--normal-strength", type=float, default=1.0,
                    help="strength of the baked normal map; 0 removes it (smooth surfaces)")
    ap.add_argument("--shape", default="soft", help="hard = keep creases sharp, soft = smooth everywhere")
    ap.add_argument("--crease-angle", type=float, default=40.0, help="hard: edges sharper than this stay sharp")
    ap.add_argument("--shape-mesh", help="untextured game mesh from ComfyUI: use it instead of simplifying here")
    ap.add_argument("--ray", type=float, default=0.03, help="transfer ray reach as a fraction of the model size")
    ap.add_argument("--no-ao", action="store_true", help="skip the ambient occlusion transfer")
    ap.add_argument("--report", required=True)
    a = ap.parse_args(argv)
    # Blender treats relative output paths oddly when no .blend is open: make everything absolute.
    for k in ("inp", "out", "thumbs", "report", "shape_mesh"):
        if getattr(a, k):
            setattr(a, k, os.path.abspath(getattr(a, k)))
    return a


def tri_count(me):
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def islands(me):
    """Connected parts, welding vertices that share a position (glTF splits at UV seams).
    Returns triangle counts per part, largest first."""
    n = len(me.vertices)
    if n == 0:
        return []
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ext = float(np.max(co.max(0) - co.min(0))) or 1.0
    _, weld = np.unique(np.round(co / (ext * 1e-5)).astype(np.int64), axis=0, return_inverse=True)
    weld = weld.ravel()
    me.calc_loop_triangles()
    tv = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tv)
    tv = weld[tv.reshape(-1, 3)]
    lab = np.arange(weld.max() + 1)
    edges = np.concatenate([tv[:, [0, 1]], tv[:, [1, 2]]])
    while True:
        a, b = lab[edges[:, 0]], lab[edges[:, 1]]
        m = np.minimum(a, b)
        new = lab.copy()
        np.minimum.at(new, edges[:, 0], m)
        np.minimum.at(new, edges[:, 1], m)
        new = new[new]
        if np.array_equal(new, lab):
            break
        lab = new
    tri_lab = lab[tv[:, 0]]
    _, counts = np.unique(tri_lab, return_counts=True)
    return sorted(counts.tolist(), reverse=True)


def filtered_kwargs(op, **kw):
    props = op.get_rna_type().properties.keys()
    return {k: v for k, v in kw.items() if k in props}


def shrink_textures(max_px, tmpdir, ob):
    report = []
    os.makedirs(tmpdir, exist_ok=True)
    used = {n.image for m in ob.data.materials if m and m.node_tree for n in m.node_tree.nodes
            if n.bl_idname == "ShaderNodeTexImage" and n.image}
    for img in list(bpy.data.images):
        if img not in used or img.type != "IMAGE" or img.size[0] == 0:
            continue
        w, h = img.size
        entry = {"name": img.name, "from": [w, h], "to": [w, h]}
        if max(w, h) > max_px:
            s = max_px / max(w, h)
            nw, nh = max(1, round(w * s)), max(1, round(h * s))
            colorspace = img.colorspace_settings.name
            img.scale(nw, nh)
            path = os.path.join(tmpdir, f"tex_{len(report)}.png")
            img.filepath_raw = path
            img.file_format = "PNG"
            img.save()
            new = bpy.data.images.load(path)
            new.colorspace_settings.name = colorspace
            new.name = img.name + "_s"
            img.user_remap(new)
            bpy.data.images.remove(img)
            entry["to"] = [nw, nh]
        report.append(entry)
    return report


def set_normal_strength(strength):
    """TRELLIS's baked normal map is noisy on flat and smooth faces: turn it down, or drop it at 0."""
    n = 0
    for mat in bpy.data.materials:
        if not mat.node_tree:
            continue
        for node in list(mat.node_tree.nodes):
            if node.bl_idname != "ShaderNodeNormalMap":
                continue
            n += 1
            if strength <= 0:  # unlink only: unused nodes and images aren't exported (removing them crashed Blender 5.3)
                for l in [l for o in node.outputs for l in o.links]:
                    mat.node_tree.links.remove(l)
            else:
                node.inputs["Strength"].default_value = strength
    return n


def bake_into(nt, node, kind, samples=1):
    for n in nt.nodes:
        n.select = False
    node.select = True
    nt.nodes.active = node
    bpy.context.scene.cycles.samples = samples
    bpy.ops.object.bake(type=kind)


def emit_swap(high, socket):
    """Make the master glow with the value of one material input (there is no bake type for metal).
    Returns a function that puts the materials back."""
    undo = []
    for mat in high.data.materials:
        if not mat or not mat.node_tree:
            continue
        nt = mat.node_tree
        out = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputMaterial" and n.is_active_output), None)
        bsdf = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
        if not out or not bsdf:
            continue
        inp = bsdf.inputs[socket]
        em = nt.nodes.new("ShaderNodeEmission")
        if inp.is_linked:
            nt.links.new(inp.links[0].from_socket, em.inputs["Color"])
        else:
            v = float(inp.default_value)
            em.inputs["Color"].default_value = (v, v, v, 1)
        old = out.inputs["Surface"].links[0].from_socket if out.inputs["Surface"].is_linked else None
        nt.links.new(em.outputs[0], out.inputs["Surface"])
        undo.append((nt, out, old, em))

    def restore():
        for nt, out, old, em in undo:
            if old:
                nt.links.new(old, out.inputs["Surface"])
            nt.nodes.remove(em)
    return restore


def pixels(img):
    px = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    return px.reshape(-1, 4)


def game_model_from_master(high, a, rep):
    """Simplified copy of the master with fresh UVs and textures transferred from the master."""
    vl = bpy.context.view_layer
    sc = bpy.context.scene
    size = max(high.dimensions) or 1.0
    given = bool(a.shape_mesh and os.path.exists(a.shape_mesh))
    rep["game_mesh"] = "comfyui" if given else "blender"
    if given:
        # ComfyUI's simplifier keeps creases crisp (Blender's rounds them off): take its mesh as it is.
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=a.shape_mesh)
        new = [o for o in bpy.data.objects if o not in before]
        parts = [o for o in new if o.type == "MESH"]
        if not parts:
            fail("the game mesh from ComfyUI (shape.glb) contains no mesh.")
        for o in parts:
            mw = o.matrix_world.copy()
            o.parent = None
            o.matrix_world = mw
        for o in new:
            if o.type != "MESH":
                bpy.data.objects.remove(o, do_unlink=True)
        bpy.ops.object.select_all(action="DESELECT")
        for o in parts:
            o.select_set(True)
        vl.objects.active = parts[0]
        if len(parts) > 1:
            bpy.ops.object.join()
        low = vl.objects.active
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    else:
        low = high.copy()
        low.data = high.data.copy()
        sc.collection.objects.link(low)
        bpy.ops.object.select_all(action="DESELECT")
        low.select_set(True)
        vl.objects.active = low
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.remove_doubles(threshold=size * 1e-5)  # weld UV-seam splits so the simplifier sees one surface
        bpy.ops.object.mode_set(mode="OBJECT")
    low.data.materials.clear()
    for layer in list(low.data.uv_layers):
        low.data.uv_layers.remove(layer)
    def collapse_to(target):
        for _ in range(4):
            cur = tri_count(low.data)
            if cur <= target:
                break
            mod = low.modifiers.new("decimate", "DECIMATE")
            mod.ratio = max(1e-5, target / cur * 0.99)
            mod.use_collapse_triangulate = True
            bpy.ops.object.modifier_apply(modifier=mod.name)

    collapse_to(a.tris)
    if given:
        pass  # keep the creases ComfyUI set
    elif a.shape == "hard":
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(a.crease_angle))
    else:
        bpy.ops.object.shade_smooth()
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.003)
    bpy.ops.object.mode_set(mode="OBJECT")

    px = max(a.tex * 2, 1024)  # transfer at double size; shrink_textures then averages it down
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    bake = sc.render.bake
    bake.use_selected_to_active = True
    bake.cage_extrusion = size * a.ray
    bake.max_ray_distance = size * a.ray * 2
    bake.margin = 16
    bake.use_pass_direct = bake.use_pass_indirect = False
    bake.use_pass_color = True

    mat = bpy.data.materials.new("prop")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    low.data.materials.append(mat)

    def tex(name, data=True):
        img = bpy.data.images.new(name, px, px, alpha=False)
        if data:
            img.colorspace_settings.name = "Non-Color"
        node = nt.nodes.new("ShaderNodeTexImage")
        node.image = img
        return node

    n_col, n_orm, n_tmp = tex("tex_color", data=False), tex("tex_orm"), tex("tex_tmp")
    bpy.ops.object.select_all(action="DESELECT")
    high.select_set(True)
    low.select_set(True)
    vl.objects.active = low

    bake_into(nt, n_col, "DIFFUSE")
    bake_into(nt, n_orm, "ROUGHNESS")
    orm = pixels(n_orm.image)
    orm[:, 1] = orm[:, 0]  # glTF packing: R = occlusion, G = roughness, B = metal
    restore = emit_swap(high, "Metallic")
    bake_into(nt, n_tmp, "EMIT")
    restore()
    orm[:, 2] = pixels(n_tmp.image)[:, 0]
    orm[:, 0] = 1.0
    if not a.no_ao:
        bake_into(nt, n_tmp, "AO", samples=24)
        orm[:, 0] = pixels(n_tmp.image)[:, 0]
    orm[:, 3] = 1.0
    n_orm.image.pixels.foreach_set(orm.ravel())

    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(n_orm.outputs["Color"], sep.inputs["Color"])
    nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
    nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
    nt.links.new(n_col.outputs["Color"], bsdf.inputs["Base Color"])
    if not a.no_ao:  # the glTF exporter reads occlusion from a node group with this exact name
        grp = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        grp.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
        g = nt.nodes.new("ShaderNodeGroup")
        g.node_tree = grp
        nt.links.new(sep.outputs["Red"], g.inputs["Occlusion"])
    if a.normal_strength > 0:
        n_nrm = tex("tex_normal")
        bake.normal_space = "TANGENT"
        bake_into(nt, n_nrm, "NORMAL")
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(n_nrm.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    nt.nodes.remove(n_tmp)

    tmp = os.path.join(a.thumbs, "_tex")
    os.makedirs(tmp, exist_ok=True)
    for node in nt.nodes:
        if node.bl_idname == "ShaderNodeTexImage":
            node.image.filepath_raw = os.path.join(tmp, node.image.name + "_full.png")
            node.image.file_format = "PNG"
            node.image.save()
    bpy.data.objects.remove(high, do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    low.select_set(True)
    vl.objects.active = low
    rep["transfer_px"] = px
    return low


def setup_render(size):
    sc = bpy.context.scene
    try:
        sc.render.engine = "BLENDER_EEVEE"
        sc.eevee.taa_render_samples = 16
    except Exception:
        sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x = sc.render.resolution_y = size
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "Standard"
    world = bpy.data.worlds.new("w")
    sc.world = world
    world.use_nodes = True
    nt = world.node_tree
    bg = nt.nodes.get("Background")
    bg.inputs[0].default_value = (0.55, 0.57, 0.6, 1)
    bg.inputs[1].default_value = 1.0
    # Light the prop with one of Blender's bundled room HDRIs so gloss and surface bumps show up
    # (a flat grey world makes every material look like paper). The camera still sees plain grey.
    hdris = sorted(glob.glob(os.path.join(os.path.dirname(bpy.app.binary_path), "*", "datafiles",
                                          "studiolights", "world", "*.exr")))
    hdri = next((h for h in hdris if "interior" in os.path.basename(h).lower()), hdris[0] if hdris else None)
    if hdri:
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
    try:
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (0.3, 0.3, 0.32, 1)
        bsdf.inputs["Roughness"].default_value = 0.9
    except Exception:
        pass
    me.materials.append(mat)
    ob.location.z = -0.0005 * radius
    bpy.context.scene.collection.objects.link(ob)


def render_views(sc, height, radius, outdir):
    cam_data = bpy.data.cameras.new("cam")
    cam_data.lens = 50
    cam = bpy.data.objects.new("cam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam
    fov = 2 * math.atan(cam_data.sensor_width / (2 * cam_data.lens))
    dist = radius / math.sin(fov / 2) * 1.05
    target = Vector((0, 0, height / 2))
    views = [("front_34", 30, 25), ("back_34", 210, 25), ("side_level", 90, 2), ("top", 30, 75)]
    paths = []
    for name, az, el in views:
        a, e = math.radians(az), math.radians(el)
        # azimuth 0 = looking from -Y (the glTF/Godot front, +Z forward)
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
    # Blender pixel rows go bottom-up: tiles 0,1 on top, 2,3 below.
    grid[size + gap:, :size] = tiles[0]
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
        fail(f"Blender could not read the GLB from ComfyUI ({e}). The file is probably damaged; regenerate it.")
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        fail("the GLB contains no mesh at all. TRELLIS.2 produced an empty result; retry with another seed.")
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
    rep = {"tris_raw": tri_count(ob.data)}
    # A full-detail master gets a new game model; an old raw model that is already near the budget is only trimmed.
    rep["from_master"] = rep["tris_raw"] > a.tris * 3
    if rep["from_master"]:
        os.makedirs(a.thumbs, exist_ok=True)
        ob = game_model_from_master(ob, a, rep)
    ob.name = ob.data.name = os.path.splitext(os.path.basename(a.out))[0]
    me = ob.data
    if rep["tris_raw"] > a.tris and not rep["from_master"]:
        for _ in range(3):
            cur = tri_count(me)
            if cur <= a.tris:
                break
            mod = ob.modifiers.new("decimate", "DECIMATE")
            mod.ratio = max(0.001, a.tris / cur * 0.98)
            mod.use_collapse_triangulate = True
            bpy.ops.object.modifier_apply(modifier=mod.name)
    rep["tris"] = tri_count(me)

    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lo, hi = co.min(0), co.max(0)
    raw_h = float(hi[2] - lo[2])
    if raw_h <= 1e-6:
        fail("the model is completely flat (zero height). Retry with another seed.")
    rep["raw_dimensions"] = (hi - lo).round(4).tolist()
    s = a.height / raw_h
    me.transform(Matrix.Scale(s, 4) @ Matrix.Translation((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])))
    me.update()
    ob.location = (0, 0, 0)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lo, hi = co.min(0), co.max(0)
    dims = hi - lo
    # Report in Godot axes: x = width, y = height, z = depth.
    rep["dimensions_m"] = {"width": round(float(dims[0]), 4), "height": round(float(dims[2]), 4),
                           "depth": round(float(dims[1]), 4)}
    rep["origin_check"] = {"min_height": round(float(lo[2]), 5),
                           "center_offset": [round(float((lo[0] + hi[0]) / 2), 5), round(float((lo[1] + hi[1]) / 2), 5)]}
    parts = islands(me)
    total = max(1, sum(parts))
    rep["parts"] = {"count": len(parts), "largest_share": round(parts[0] / total, 3) if parts else 0,
                    "significant": sum(1 for p in parts if p / total >= 0.02),
                    "tiny_fragments": sum(1 for p in parts if p / total < 0.002)}
    rep["materials"] = len(me.materials)
    rep["normal_strength"] = a.normal_strength
    rep["normal_maps"] = set_normal_strength(a.normal_strength)
    rep["textures"] = shrink_textures(a.tex, os.path.join(a.thumbs, "_tex"), ob)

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
    rep["render_engine"] = sc.render.engine
    rep["thumbnails"] = views + [os.path.join(a.thumbs, "preview.png")]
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
