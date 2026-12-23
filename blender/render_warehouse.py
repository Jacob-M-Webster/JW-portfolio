"""Builds a tire warehouse and renders it for the Michelin scene. Plain tires, no brand marks.

    blender -b -P blender/render_warehouse.py -- OUT_DIR [wide|tall] [base|lights|both] [scale] [samples]

Writes OUT_DIR/<shape>_base.png, plus <shape>_light_00.png and so on: the same view lit only by
the check signs over one pair of bays. The page adds those on top to switch each bay on.
blender/pack_warehouse.py turns them into the files the site loads.

Units are meters. The aisle runs along +Y, away from the camera.
"""
import math
import os
import random
import sys

import bpy
from mathutils import Matrix, Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "blender"))
from parts import Part, clear  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
OUT = os.path.abspath(args[0])
SHAPE = args[1] if len(args) > 1 else "wide"
WHAT = args[2] if len(args) > 2 else "base"
SCALE = float(args[3]) if len(args) > 3 else 1.0
SAMPLES = int(args[4]) if len(args) > 4 else 192

BAYS = 10
BAY_W, DEPTH, AISLE = 2.75, 1.05, 4.6
LEVELS, LEVEL_H, FIRST = 5, 1.42, 0.12
TOP = FIRST + LEVELS * LEVEL_H
TIRE_R, TIRE_W = 0.385, 0.232
rng = random.Random(5)


# ---------- materials ----------
def shader(name, color, rough, metal=0.0, noise=0.0, scale=6.0, bump=0.0, vary=0.0, coat=0.0, emit=None):
    """A plain material, optionally with uneven color and roughness, bumps, and per-object variation."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    if emit:
        b.inputs["Emission Color"].default_value = (*emit[0], 1)
        b.inputs["Emission Strength"].default_value = emit[1]
    if noise or bump:
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        n = nt.nodes.new("ShaderNodeTexNoise")
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = 7
        n.inputs["Roughness"].default_value = 0.62
        nt.links.new(geo.outputs["Position"], n.inputs["Vector"])
        fac = n.outputs["Fac"] if "Fac" in n.outputs else n.outputs[0]
        if noise:
            ramp = nt.nodes.new("ShaderNodeMapRange")
            ramp.inputs["From Min"].default_value, ramp.inputs["From Max"].default_value = 0.3, 0.7
            ramp.inputs["To Min"].default_value, ramp.inputs["To Max"].default_value = 1 - noise, 1 + noise
            nt.links.new(fac, ramp.inputs["Value"])
            hsv = nt.nodes.new("ShaderNodeHueSaturation")
            hsv.inputs["Color"].default_value = (*color, 1)
            nt.links.new(ramp.outputs[0], hsv.inputs["Value"])
            nt.links.new(hsv.outputs[0], b.inputs["Base Color"])
            r = nt.nodes.new("ShaderNodeMath")
            r.operation = "MULTIPLY"
            r.inputs[1].default_value = rough
            nt.links.new(ramp.outputs[0], r.inputs[0])
            nt.links.new(r.outputs[0], b.inputs["Roughness"])
        if bump:
            bn = nt.nodes.new("ShaderNodeBump")
            bn.inputs["Strength"].default_value = bump
            bn.inputs["Distance"].default_value = 0.004
            nt.links.new(fac, bn.inputs["Height"])
            nt.links.new(bn.outputs[0], b.inputs["Normal"])
    if vary:
        info = nt.nodes.new("ShaderNodeObjectInfo")
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = 1 - vary, 1 + vary
        nt.links.new(info.outputs["Random"], mr.inputs["Value"])
        hsv = nt.nodes.new("ShaderNodeHueSaturation")
        hsv.inputs["Color"].default_value = (*color, 1)
        nt.links.new(mr.outputs[0], hsv.inputs["Value"])
        nt.links.new(hsv.outputs[0], b.inputs["Base Color"])
    return m


def finish(p, mats):
    """Turn a Part into a mesh with these materials, by slot name."""
    me = bpy.data.meshes.new(p.name)
    import bmesh
    bmesh.ops.recalc_face_normals(p.bm, faces=p.bm.faces)
    for f in p.bm.faces:
        f.smooth = True
    for e in p.bm.edges:
        e.smooth = len(e.link_faces) == 2 and e.calc_face_angle(0) < math.radians(35)
    p.bm.to_mesh(me)
    p.bm.free()
    for m in p.mats:
        me.materials.append(mats[m])
    return me


def put(me, x=0.0, y=0.0, z=0.0, turn=0.0, flip=False):
    ob = bpy.data.objects.new(me.name, me)
    ob.matrix_world = Matrix.Translation((x, y, z)) @ Matrix.Rotation(turn + (math.pi if flip else 0), 4, "Z")
    bpy.context.scene.collection.objects.link(ob)
    return ob


# ---------- models ----------
def tire_mesh(mats, label):
    """A tire lying flat, sitting on z = 0, with real grooves around it."""
    p, R, W = Part("tire_label" if label else "tire"), TIRE_R, TIRE_W
    idx, n = p.slot("rubber"), 72
    side = [(R - 0.016, W * 0.86), (R - 0.03, W * 0.94), (R - 0.045, W * 0.965), (R - 0.05, W * 0.985),
            (R - 0.056, W * 0.97), (R - 0.09, W), (R - 0.096, W * 1.012), (R - 0.102, W), (R - 0.118, W * 0.985),
            (R - 0.122, W * 0.95), (R - 0.135, W * 0.93), (R - 0.139, W * 0.86)]
    loop = side + [(r, W - z) for r, z in reversed(side)]
    rings = [[p.bm.verts.new((r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z))
              for i in range(n)] for r, z in loop]
    for a, b in zip(rings, rings[1:] + rings[:1]):
        for i in range(n):
            j = (i + 1) % n
            p.bm.faces.new((a[i], a[j], b[j], b[i])).material_index = idx
    # Five ribs of tread blocks, slanted differently
    ribs = [(0.02, 0.058, 0.35), (0.066, 0.1, 0.55), (0.107, 0.128, 0.0), (0.135, 0.169, -0.55), (0.177, 0.215, -0.35)]
    count = 64
    for k, (z0, z1, slant) in enumerate(ribs):
        gap = 0.0 if slant == 0 else 0.2
        for i in range(count):
            a0 = 2 * math.pi * (i + gap / 2 + k * 0.37) / count
            a1 = a0 + 2 * math.pi * (1 - gap) / count
            s = slant * 2 * math.pi / count
            corners = [(a0, z0), (a1, z0), (a1 + s, z1), (a0 + s, z1)]
            low = [p.bm.verts.new(((R - 0.02) * math.cos(a), (R - 0.02) * math.sin(a), z)) for a, z in corners]
            top = [p.bm.verts.new((R * math.cos(a), R * math.sin(a), z)) for a, z in corners]
            p.bm.faces.new(top).material_index = idx
            for u in range(4):
                v = (u + 1) % 4
                p.bm.faces.new((low[u], low[v], top[v], top[u])).material_index = idx
    if label:
        paper, ink = p.slot("paper"), p.slot("ink")
        r = R + 0.0015

        def patch(a0, a1, z0, z1, lift, slot):
            p.bm.faces.new([p.bm.verts.new(((r + lift) * math.cos(a), (r + lift) * math.sin(a), z))
                            for a, z in ((a0, z0), (a1, z0), (a1, z1), (a0, z1))]).material_index = slot
        for i in range(4):
            patch(-0.16 + 0.08 * i, -0.08 + 0.08 * i, 0.07, 0.155, 0, paper)
        x = -0.12
        while x < 0.1:
            w = rng.choice((0.004, 0.007, 0.011))
            patch(x, x + w, 0.09, 0.122, 0.0008, ink)
            x += w + rng.choice((0.005, 0.009))
        patch(-0.12, 0.03, 0.133, 0.142, 0.0008, ink)
    return finish(p, mats)


def pallet_mesh(mats):
    p, w, d = Part("pallet"), 0.8, 1.0
    for i in range(6):
        y = -d / 2 + 0.05 + i * (d - 0.1) / 5
        p.box(-w / 2, w / 2, y - 0.05, y + 0.05, 0.118, 0.14, "wood", bevel=0.003)
    for x in (-w / 2 + 0.05, 0, w / 2 - 0.05):
        p.box(x - 0.05, x + 0.05, -d / 2, d / 2, 0.096, 0.118, "wood")
        for y in (-d / 2 + 0.07, 0, d / 2 - 0.07):
            p.box(x - 0.05, x + 0.05, y - 0.07, y + 0.07, 0.022, 0.096, "wood")
        p.box(x - 0.05, x + 0.05, -d / 2, d / 2, 0, 0.022, "wood")
    return finish(p, mats)


def upright_mesh(mats):
    """A rack frame, seen along the aisle: two perforated posts joined by bracing."""
    p, h = Part("upright"), TOP + 0.25
    for y in (-DEPTH / 2, DEPTH / 2):
        p.box(-0.05, 0.05, y - 0.035, y + 0.035, 0, h, "blue", bevel=0.004)
        p.box(-0.09, 0.09, y - 0.07, y + 0.07, 0, 0.012, "blue", bevel=0.003)
        z = 0.1
        while z < h - 0.05:
            for side in (-1, 1):
                for x in (-0.024, 0.024):
                    p.box(x - 0.007, x + 0.007, side * 0.036 + y - 0.0012, side * 0.036 + y + 0.0012, z, z + 0.032, "hole")
            for dx in (-0.051, 0.051):
                p.box(dx - 0.0012, dx + 0.0012, y - 0.01, y + 0.01, z, z + 0.032, "hole")
            z += 0.075
    z, k = 0.25, 0
    while z < h - 1.0:
        a, b = (-DEPTH / 2, DEPTH / 2) if k % 2 else (DEPTH / 2, -DEPTH / 2)
        p.tube([(0, a, z), (0, b, z + 0.85)], 0.017, "blue", n=8)
        z, k = z + 0.85, k + 1
    for z in (0.22, h - 0.12):
        p.tube([(0, -DEPTH / 2, z), (0, DEPTH / 2, z)], 0.017, "blue", n=8)
    return finish(p, mats)


def beam_mesh(mats):
    """The beam at the front of a shelf, with the plates that hook into the posts."""
    p, L = Part("beam"), BAY_W - 0.1
    p.box(-L / 2, L / 2, -0.022, 0.022, 0, 0.115, "orange", bevel=0.006)
    p.box(-L / 2, L / 2, -0.028, -0.02, 0.035, 0.08, "orange")
    for s in (-1, 1):
        p.box(s * L / 2 - 0.028, s * L / 2 + 0.028, -0.032, 0.03, -0.06, 0.17, "orange", bevel=0.004)
        for z in (-0.03, 0.055, 0.14):
            p.box(s * L / 2 - 0.007, s * L / 2 + 0.007, -0.035, -0.031, z - 0.007, z + 0.007, "steel")
    return finish(p, mats)


def check_mesh(name, mats, slot):
    """A check mark as a bent tube, standing upright and facing the camera."""
    p = Part(name)
    pts = [(-0.27, 0.0, 0.02), (-0.09, 0.0, -0.17), (0.28, 0.0, 0.26)]
    path = []
    for a, b in zip(pts, pts[1:]):
        path += [tuple(a[i] + (b[i] - a[i]) * t / 6 for i in range(3)) for t in range(6)]
    p.tube(path + [pts[-1]], 0.05, slot, n=14)
    return finish(p, mats)


# ---------- the room ----------
def build():
    clear()
    M = {
        "rubber": shader("rubber", (0.022, 0.022, 0.024), 0.62, vary=0.35),
        "paper": shader("paper", (0.78, 0.78, 0.75), 0.6),
        "ink": shader("ink", (0.02, 0.02, 0.02), 0.6),
        "wood": shader("wood", (0.46, 0.30, 0.165), 0.75, noise=0.28, scale=9, bump=0.3),
        "blue": shader("blue", (0.012, 0.09, 0.42), 0.38, noise=0.12, scale=3, coat=0.2),
        "orange": shader("orange", (0.86, 0.27, 0.012), 0.38, noise=0.1, scale=3, coat=0.2),
        "hole": shader("hole", (0.004, 0.006, 0.012), 0.9),
        "steel": shader("steel", (0.5, 0.5, 0.5), 0.35, metal=1),
        "floor": shader("floor", (0.27, 0.27, 0.265), 0.27, noise=0.1, scale=2.2, bump=0.05),
        "joint": shader("joint", (0.05, 0.05, 0.05), 0.8),
        "line": shader("line", (0.75, 0.5, 0.04), 0.5, noise=0.25, scale=5),
        "wall": shader("wall", (0.2, 0.215, 0.23), 0.7),
        "roof": shader("roof", (0.2, 0.21, 0.22), 0.6, metal=0.2),
        "sky": shader("sky", (0, 0, 0), 1, emit=((0.76, 0.88, 1.0), 8.5)),
        "off": shader("off", (0.06, 0.075, 0.07), 0.25, coat=0.6),
    }
    tires = [tire_mesh(M, False), tire_mesh(M, True)]
    pallet, upright, beam = pallet_mesh(M), upright_mesh(M), beam_mesh(M)

    length = BAYS * BAY_W
    signs = []
    # Two rows of racks each side, back to back, so the shelves fill the view
    for side, row in ((-1, 0), (1, 0), (-1, 1), (1, 1)):
        x = side * (AISLE / 2 + DEPTH / 2 + row * (DEPTH + 0.22))
        turn = -side * math.pi / 2   # local -Y faces the aisle
        for i in range(BAYS + 1):
            put(upright, x, i * BAY_W, 0, turn)
        for i in range(BAYS):
            y = (i + 0.5) * BAY_W
            for lv in range(LEVELS):
                z = FIRST + lv * LEVEL_H
                if lv:
                    for front in (-1, 1):
                        put(beam, x - side * front * DEPTH / 2, y, z - 0.115, turn, flip=front < 0)
                for s in (-1, 0, 1):
                    px, py = x + rng.uniform(-0.02, 0.02), y + s * 0.87 + rng.uniform(-0.02, 0.02)
                    base = z if lv else 0.0
                    put(pallet, px, py, base, turn + rng.uniform(-0.015, 0.015))
                    high = rng.choice((5, 5, 5, 4, 4, 3)) if lv < LEVELS - 1 else rng.choice((3, 4, 5, 5))
                    for k in range(high):
                        # Labels face the aisle, more or less
                        face = math.pi if side > 0 else 0
                        put(rng.choice((tires[1], tires[1], tires[0])), px + rng.uniform(-0.012, 0.012), py + rng.uniform(-0.012, 0.012),
                            base + 0.142 + k * TIRE_W * 1.004, face + rng.gauss(0, 0.45))
            if not row:
                signs.append((i, side, x - side * 0.2, y))

    # Floor, joints and aisle lines
    p = Part("floor")
    p.box(-14, 14, -14, length + 9, -0.1, 0, "floor")
    for y in range(-10, int(length) + 9, 5):
        p.box(-14, 14, y - 0.004, y + 0.004, -0.01, 0.0006, "joint")
    p.box(-0.004, 0.004, -14, length + 9, -0.01, 0.0006, "joint")
    for s in (-1, 1):
        p.box(s * (AISLE / 2 - 0.16) - 0.045, s * (AISLE / 2 - 0.16) + 0.045, -14, length + 1, -0.01, 0.0012, "line")
    put(finish(p, M))

    # Shell: far wall with a loading door, side walls, and a ribbed roof with skylights
    p, H = Part("shell"), 11.5
    p.box(-14, 14, length + 8.8, length + 9, 0, H, "wall")
    for s in (-1, 1):
        p.box(s * 14 - 0.1, s * 14 + 0.1, -14, length + 9, 0, H, "wall")
    for i in range(140):
        x = -14 + i * 0.2
        p.box(x, x + 0.1, -14, length + 9, H, H + 0.06, "roof")
    p.box(-14, 14, -14, length + 9, H + 0.06, H + 0.1, "roof")
    for y in range(-12, int(length) + 9, 6):
        p.box(-14, 14, y - 0.1, y + 0.1, H - 0.45, H, "roof", bevel=0.01)
    for x in (-8.4, 0, 8.4):
        for y in range(-9, int(length) + 6, 6):
            p.box(x - 1.1, x + 1.1, y - 2.2, y + 2.2, H - 0.03, H - 0.01, "sky")
    put(finish(p, M))
    return M, signs


def add_signs(M, signs, lit=None):
    """A check over every bay. Bays numbered `lit` glow and light up their surroundings."""
    dark = check_mesh("check_off", M, "off")
    M["on"] = shader("on", (0, 0, 0), 1, emit=((0.06, 1.0, 0.3), 1.6))
    bright = check_mesh("check_on", M, "on")
    for i, side, x, y in signs:
        ob = put(bright if i == lit else dark, x, y, TOP + 1.05)
        if i == lit:
            light = bpy.data.lights.new("spill", "AREA")
            light.energy, light.color, light.size, light.size_y = 125, (0.26, 1.0, 0.46), 0.4, 2.2
            light.shape, light.spread = "RECTANGLE", math.radians(95)
            lo = bpy.data.objects.new("spill", light)
            # Hangs over the aisle and shines back down the face of its own bay
            here = Vector((side * (AISLE / 2 - 1.25), y, TOP + 0.9))
            aim = Vector((side * (AISLE / 2 + 0.25), y, 3.2)) - here
            lo.matrix_world = Matrix.Translation(here) @ aim.to_track_quat("-Z", "Y").to_matrix().to_4x4()
            lo.visible_camera = False
            bpy.context.scene.collection.objects.link(lo)
        ob["sign"] = True


def camera():
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    if SHAPE == "wide":
        eye, look, fov = Vector((0, -4.4, 8.75)), Vector((0, 11, 3.6)), 66
    else:
        eye, look, fov = Vector((0, -7.5, 9.2)), Vector((0, 11, 3.9)), 40
    cam.data.sensor_fit, cam.data.angle = "HORIZONTAL", math.radians(fov)
    cam.matrix_world = Matrix.Translation(eye) @ (look - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4()
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam


def settings(scale, samples):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples, sc.cycles.use_denoising = samples, True
    sc.cycles.max_bounces, sc.cycles.diffuse_bounces, sc.cycles.glossy_bounces = 6, 4, 3
    sc.cycles.sample_clamp_indirect = 4
    sc.cycles.caustics_reflective = sc.cycles.caustics_refractive = False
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
    w, h = (2560, 1440) if SHAPE == "wide" else (1080, 1920)
    sc.render.resolution_x, sc.render.resolution_y = int(w * scale), int(h * scale)
    sc.world = sc.world or bpy.data.worlds.new("World")
    sc.world.use_nodes = True
    bg = next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[1].default_value = 0
    return sc


os.makedirs(OUT, exist_ok=True)
materials, all_signs = build()
camera()
if WHAT in ("base", "both"):
    add_signs(materials, all_signs)
    scene = settings(SCALE, SAMPLES)
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = 0.0
    scene.render.filepath = os.path.join(OUT, f"{SHAPE}_base.png")
    bpy.ops.render.render(write_still=True)
if WHAT in ("lights", "both"):
    sky = next(n for n in materials["sky"].node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    sky.inputs["Emission Strength"].default_value = 0
    pick = range(BAYS) if len(args) <= 5 else [int(v) for v in args[5].split(",")]
    for bay in pick:
        for ob in [o for o in bpy.data.objects if o.get("sign") or o.type == "LIGHT"]:
            bpy.data.objects.remove(ob)
        add_signs(materials, all_signs, lit=bay)
        scene = settings(SCALE * 0.5, SAMPLES)
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
        scene.render.filepath = os.path.join(OUT, f"{SHAPE}_light_{bay:02d}.png")
        bpy.ops.render.render(write_still=True)
