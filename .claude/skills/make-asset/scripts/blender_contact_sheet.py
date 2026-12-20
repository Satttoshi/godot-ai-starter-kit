"""Runs INSIDE Blender (5.3): lays out preview images in a labelled grid and renders one PNG.

blender -b --factory-startup --python blender_contact_sheet.py -- --out sheet.png --items items.json
items.json: [{"image": "path/preview.png", "label": "wooden_stool  (needs_review)"}, ...]
"""
import argparse
import json
import math
import sys

import bpy


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--items", required=True)
    ap.add_argument("--tile", type=int, default=420, help="pixels per tile")
    a = ap.parse_args(argv)
    items = json.load(open(a.items, encoding="utf-8"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    n = len(items)
    cols = min(4, max(1, math.ceil(math.sqrt(n))))
    rows = math.ceil(n / cols)
    cell_w, cell_h, label_h = 1.0, 1.15, 0.15
    for i, it in enumerate(items):
        c, r = i % cols, i // cols
        x, y = c * cell_w, -r * cell_h
        img = bpy.data.images.load(it["image"])
        mat = bpy.data.materials.new(f"m{i}")
        mat.use_nodes = True
        nt = mat.node_tree
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        emit = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(tex.outputs["Color"], emit.inputs["Color"])
        out = nt.nodes.get("Material Output")
        nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
        bpy.ops.mesh.primitive_plane_add(size=0.96, location=(x, y, 0))
        plane = bpy.context.active_object
        plane.data.materials.append(mat)
        txt = bpy.data.curves.new(f"t{i}", "FONT")
        txt.body = it["label"]
        txt.size = 0.055
        txt.align_x = "CENTER"
        tob = bpy.data.objects.new(f"t{i}", txt)
        tob.location = (x, y - 0.48 - label_h * 0.6, 0.001)
        tmat = bpy.data.materials.new(f"tm{i}")
        tmat.use_nodes = True
        tnt = tmat.node_tree
        te = tnt.nodes.new("ShaderNodeEmission")
        te.inputs["Color"].default_value = (1, 1, 1, 1)
        tnt.links.new(te.outputs["Emission"], tnt.nodes.get("Material Output").inputs["Surface"])
        txt.materials.append(tmat)
        sc.collection.objects.link(tob)
    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    w, h = cols * cell_w, rows * cell_h
    cam_data.ortho_scale = max(w, h)
    cam = bpy.data.objects.new("cam", cam_data)
    cam.location = ((cols - 1) * cell_w / 2, -(rows - 1) * cell_h / 2 - label_h / 2, 5)
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.render.engine = "BLENDER_EEVEE"
    sc.view_settings.view_transform = "Standard"
    sc.render.resolution_x = int(a.tile * cols)
    sc.render.resolution_y = int(a.tile * cols * h / w) if w >= h else int(a.tile * rows * 1.15)
    if h > w:
        sc.render.resolution_x = int(sc.render.resolution_y * w / h)
    world = bpy.data.worlds.new("w")
    sc.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.08, 0.08, 0.09, 1)
    sc.render.filepath = a.out
    bpy.ops.render.render(write_still=True)
    print("SHEET_OK", flush=True)


main()
