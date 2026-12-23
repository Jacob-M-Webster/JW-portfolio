"""Renders the finished name with Cycles, as the quality target for the live scene.

Run headless:  blender -b -P blender/render_still.py -- layout.json out.png [samples] [width]
layout.json comes from:  node blender/layout.mjs > layout.json
"""
import json
import math
import os
import sys

import bpy
from mathutils import Matrix, Quaternion, Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
layout = json.load(open(args[0]))
samples = int(args[2]) if len(args) > 2 else 256
width = int(args[3]) if len(args) > 3 else 2400

for ob in list(bpy.data.objects):
    bpy.data.objects.remove(ob)
bpy.ops.import_scene.gltf(filepath=os.path.join(ROOT, "src/scripts/scene/opening.glb"))
source = {ob.name: ob for ob in bpy.data.objects if ob.type == "MESH"}
for ob in source.values():
    ob.hide_render = True


def linear(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]


def plastic(h, rough=0.34):
    m = bpy.data.materials.get(h) or bpy.data.materials.new(h)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*linear(h), 1)
    b.inputs["Roughness"].default_value = rough
    return m


meshes = {}


def place(kind, color, matrix):
    if (kind, color) not in meshes:
        me = source[kind].data.copy()
        me.materials.clear()
        me.materials.append(plastic(color))
        meshes[kind, color] = me
    ob = bpy.data.objects.new(kind, meshes[kind, color])
    ob.matrix_world = matrix
    bpy.context.scene.collection.objects.link(ob)


for b in layout["bricks"]:   # positions arrive Y-up
    (x, y, z), (qx, qy, qz, qw) = b["p"], b["q"]
    place(b["t"], b["c"], Matrix.Translation((x, -z, y)) @ Quaternion((qw, qx, -qz, qy)).to_matrix().to_4x4())
PLATE = layout["plate"]
for x in range(-50, 50):
    for y in range(-26, 34):
        place("plate_stud", PLATE, Matrix.Translation((x + 0.5, y, 0)))
bpy.ops.mesh.primitive_plane_add(size=400)
bpy.context.object.data.materials.append(plastic(PLATE))

sc = bpy.context.scene
sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
sun.data.energy, sun.data.angle, sun.data.color = 3.6, math.radians(3), (1, 0.93, 0.84)
sun.rotation_euler = Vector((72, -56, -64)).to_track_quat("-Z", "Y").to_euler()
sc.collection.objects.link(sun)
sc.world = sc.world or bpy.data.worlds.new("World")
sc.world.use_nodes = True
bg = next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND")
bg.inputs[0].default_value, bg.inputs[1].default_value = (0.75, 0.85, 1, 1), 0.45

cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
cam.data.sensor_fit, cam.data.angle = "VERTICAL", math.radians(26)
cam.location = (0, 4, 26 / math.tan(math.radians(13)))
cam.data.clip_end = 500
sc.collection.objects.link(cam)
sc.camera = cam

sc.render.engine = "CYCLES"
sc.cycles.samples = samples
sc.cycles.use_denoising = True
prefs = bpy.context.preferences.addons["cycles"].preferences
for kind in ("OPTIX", "CUDA", "METAL", "HIP"):   # use the graphics card when there is one
    try:
        prefs.compute_device_type = kind
        prefs.refresh_devices()
        if any(d.type == kind for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == kind
            sc.cycles.device = "GPU"
            break
    except TypeError:
        continue
sc.view_settings.view_transform = "Standard"
sc.render.resolution_x, sc.render.resolution_y = width, width * 9 // 16
sc.render.filepath = os.path.abspath(args[1])
bpy.ops.render.render(write_still=True)
