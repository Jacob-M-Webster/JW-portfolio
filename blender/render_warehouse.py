"""Builds a tire warehouse and renders it for the Michelin scene. Plain tires, no brand marks.

    blender -b -P blender/render_warehouse.py -- OUT_DIR SHAPE WHAT [scale] [samples] [camera height]

SHAPE is wide or tall. WHAT is one of:
    base         the warehouse with every lamp off
    lights       one picture per group of lamps, each showing only the light from that group
    all          everything on, as a check on how the groups add up
    ticks        a mask showing only the painted checks
    0,1,2        just those groups
    blend        no picture: saves OUT_DIR/warehouse.blend with everything on, to open in Blender

Pictures are saved without tone mapping so they can be added together. The page does the rest:
blender/pack_warehouse.py turns them into the files the site loads.

Units are meters. The main aisle runs along +Y, away from the camera.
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
HEIGHT = float(args[5]) if len(args) > 5 else 7.5   # level with the top shelf

FIRST_BAY, BAYS = -3, 45                      # a few bays sit beside and behind the camera
BAY_W, DEPTH = 2.75, 1.05
AISLE, SIDE_AISLE, BACK_GAP = 4.6, 3.4, 0.22
BLOCKS = 6                                    # double rows of racks on each side
LEVELS, LEVEL_H, FIRST = 5, 1.42, 0.12
TOP = FIRST + LEVELS * LEVEL_H
ROOF, LAMP_Z = 16.0, 14.3
TIRE_R, TIRE_W = 0.385, 0.232
BLOCK_W = 2 * DEPTH + BACK_GAP
rng = random.Random(5)

# Lamps come on in these groups: (main aisle?, first bay, last bay), nearest first
GROUPS = [(True, 0, 1), (True, 2, 3), (True, 4, 5), (True, 6, 7), (True, 8, 9), (True, 10, 11), (True, 12, 15),
          (True, 16, 19), (True, 20, 25), (True, 26, 33), (True, 34, 44),
          (False, 0, 2), (False, 3, 6), (False, 7, 12), (False, 13, 22), (False, 23, 44)]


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


def sign_mesh(mats):
    """A small aisle marker on two short posts."""
    p = Part("sign")
    p.box(-0.36, 0.36, -0.02, 0.02, 0.3, 0.82, "board", bevel=0.004)
    for x in (-0.26, 0.26):
        p.box(x - 0.015, x + 0.015, -0.012, 0.03, 0, 0.7, "steel")
    return finish(p, mats)


def tick_mesh(mats):
    """The check painted on a sign: a flat shape with square ends, like a stencil."""
    p = Part("tick")
    a, b, c, w = Vector((-0.165, 0.575)), Vector((-0.05, 0.46)), Vector((0.165, 0.68)), 0.036
    d1, d2 = (b - a).normalized(), (c - b).normalized()
    n1, n2 = Vector((-d1.y, d1.x)), Vector((-d2.y, d2.x))
    m = (n1 + n2).normalized()
    m = m / m.dot(n1)
    pts = [a - n1 * w, b - m * w, c - n2 * w, c + n2 * w, b + m * w, a + n1 * w]
    p.bm.faces.new([p.bm.verts.new((v.x, -0.0215, v.y)) for v in pts]).material_index = p.slot("paint")
    return finish(p, mats)


def lamp_mesh(mats, on):
    """A long factory lamp, open underneath."""
    p = Part("lamp_on" if on else "lamp")
    p.box(-0.16, 0.16, -0.95, 0.95, 0.03, 0.12, "housing", bevel=0.01)
    p.box(-0.13, 0.13, -0.92, 0.92, 0.02, 0.031, "glow" if on else "glass")
    for y in (-0.7, 0.7):
        p.box(-0.006, 0.006, y - 0.006, y + 0.006, 0.12, ROOF - LAMP_Z - 0.4, "steel")
    return finish(p, mats)


# ---------- the building ----------
def bay_collection(n, tires, pallet, beam):
    """One bay of shelving, filled. Local -Y faces the aisle and the bay is centered on x = 0."""
    col = bpy.data.collections.new(f"bay_{n}")

    def add(me, x, y, z, turn=0.0):
        ob = bpy.data.objects.new(me.name, me)
        ob.matrix_world = Matrix.Translation((x, y, z)) @ Matrix.Rotation(turn, 4, "Z")
        col.objects.link(ob)
    for lv in range(LEVELS):
        z = FIRST + lv * LEVEL_H if lv else 0.0
        if lv:
            add(beam, 0, -DEPTH / 2, z - 0.115)
            add(beam, 0, DEPTH / 2, z - 0.115, math.pi)
        for s in (-1, 0, 1):
            x, y = s * 0.87 + rng.uniform(-0.02, 0.02), rng.uniform(-0.02, 0.02)
            add(pallet, x, y, z, rng.uniform(-0.015, 0.015))
            for k in range(rng.choice((5, 5, 5, 5, 4, 4, 3))):
                add(rng.choice((tires[1], tires[1], tires[0])), x + rng.uniform(-0.012, 0.012), y + rng.uniform(-0.012, 0.012),
                    z + 0.142 + k * TIRE_W * 1.004, -math.pi / 2 + rng.gauss(0, 0.45))
    return col


def haze(materials, color, strength):
    """Distant things fade, as they do in a big dusty building."""
    for m in materials:
        nt = m.node_tree
        out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
        if "haze" not in nt.nodes:
            path = nt.nodes.new("ShaderNodeLightPath")
            prev = path.outputs["Ray Length"]
            for op, value in (("SUBTRACT", 18), ("MAXIMUM", 0), ("DIVIDE", -62), ("EXPONENT", None)):
                n = nt.nodes.new("ShaderNodeMath")
                n.operation = op
                nt.links.new(prev, n.inputs[0])
                if value is not None:
                    n.inputs[1].default_value = value
                prev = n.outputs[0]
            flip = nt.nodes.new("ShaderNodeMath")
            flip.operation = "SUBTRACT"
            flip.inputs[0].default_value = 1
            nt.links.new(prev, flip.inputs[1])
            only = nt.nodes.new("ShaderNodeMath")
            only.operation = "MULTIPLY"
            nt.links.new(flip.outputs[0], only.inputs[0])
            nt.links.new(path.outputs["Is Camera Ray"], only.inputs[1])
            em = nt.nodes.new("ShaderNodeEmission")
            em.name = "haze"
            mix = nt.nodes.new("ShaderNodeMixShader")
            before = out.inputs["Surface"].links[0].from_socket
            nt.links.new(only.outputs[0], mix.inputs[0])
            nt.links.new(before, mix.inputs[1])
            nt.links.new(em.outputs[0], mix.inputs[2])
            nt.links.new(mix.outputs[0], out.inputs["Surface"])
        nt.nodes["haze"].inputs["Color"].default_value = (*color, 1)
        nt.nodes["haze"].inputs["Strength"].default_value = strength


def build():
    clear()
    M = {
        "rubber": shader("rubber", (0.024, 0.024, 0.026), 0.6, vary=0.4),
        "paper": shader("paper", (0.78, 0.78, 0.75), 0.6),
        "ink": shader("ink", (0.02, 0.02, 0.02), 0.6),
        "wood": shader("wood", (0.46, 0.30, 0.165), 0.75, noise=0.28, scale=9, bump=0.3),
        "blue": shader("blue", (0.012, 0.09, 0.42), 0.38, noise=0.12, scale=3, coat=0.2),
        "orange": shader("orange", (0.84, 0.25, 0.012), 0.38, noise=0.1, scale=3, coat=0.2),
        "hole": shader("hole", (0.004, 0.006, 0.012), 0.9),
        "steel": shader("steel", (0.5, 0.5, 0.5), 0.35, metal=1),
        "floor": shader("floor", (0.27, 0.265, 0.25), 0.24, noise=0.09, scale=2.2, bump=0.05),
        "joint": shader("joint", (0.07, 0.07, 0.07), 0.8),
        "line": shader("line", (0.75, 0.5, 0.04), 0.5, noise=0.25, scale=5),
        "wall": shader("wall", (0.24, 0.26, 0.28), 0.7),
        "roof": shader("roof", (0.3, 0.31, 0.33), 0.55, metal=0.2),
        "sky": shader("sky", (0, 0, 0), 1, emit=((0.62, 0.8, 1.0), 0.55)),
        "board": shader("board", (0.035, 0.038, 0.042), 0.55),
        "paint": shader("paint", (0.86, 0.85, 0.8), 0.6, emit=((1, 0.97, 0.9), 0.22)),
        "housing": shader("housing", (0.35, 0.36, 0.37), 0.5),
        "glass": shader("glass", (0.3, 0.31, 0.32), 0.4),
        "glow": shader("glow", (0, 0, 0), 1, emit=((1.0, 0.9, 0.76), 5)),
    }
    tires = [tire_mesh(M, False), tire_mesh(M, True)]
    pallet, upright, beam = pallet_mesh(M), upright_mesh(M), beam_mesh(M)
    bays = [bay_collection(n, tires, pallet, beam) for n in range(14)]
    sign, lamp = sign_mesh(M), lamp_mesh(M, False)
    scene = bpy.context.scene

    for side in (-1, 1):
        for block in range(BLOCKS):
            inner = AISLE / 2 + block * (BLOCK_W + SIDE_AISLE)
            for row, back in ((inner + DEPTH / 2, False), (inner + BLOCK_W - DEPTH / 2, True)):
                x = side * row
                # Front rows face the aisle nearer the middle, back rows face the next one out
                turn = side * math.pi / 2 * (1 if back else -1)
                for i in range(FIRST_BAY, BAYS + 1):
                    put(upright, x, i * BAY_W, 0, turn)
                for i in range(FIRST_BAY, BAYS):
                    ob = bpy.data.objects.new("bay", None)
                    ob.instance_type, ob.instance_collection = "COLLECTION", rng.choice(bays)
                    ob.matrix_world = Matrix.Translation((x, (i + 0.5) * BAY_W, 0)) @ Matrix.Rotation(turn, 4, "Z")
                    scene.collection.objects.link(ob)
                    if not back and has_sign(i):
                        put(sign, x - side * 0.3, (i + 0.5) * BAY_W, TOP + 0.02)
    # Something going on in the side aisles
    for side, aisle, y in ((-1, 1, 9), (1, 1, 15), (1, 2, 24), (-1, 2, 31), (-1, 1, 38), (1, 1, 47)):
        x = side * (AISLE / 2 + aisle * BLOCK_W + (aisle - 0.5) * SIDE_AISLE)
        for dy in (0, 1.2):
            put(pallet, x, y + dy, 0, 0.05)
            for k in range(rng.choice((6, 7, 8))):
                put(tires[1], x, y + dy, 0.142 + k * TIRE_W * 1.004, rng.uniform(0, 6))

    near, far = FIRST_BAY * BAY_W - 6, BAYS * BAY_W + 4
    half = AISLE / 2 + BLOCKS * (BLOCK_W + SIDE_AISLE)
    p = Part("floor")
    p.box(-half, half, near, far, -0.1, 0, "floor")
    for y in range(int(near), int(far), 6):
        p.box(-half, half, y - 0.004, y + 0.004, -0.01, 0.0006, "joint")
    for a in range(-BLOCKS, BLOCKS + 1):
        c = aisle_x(a)
        w = (AISLE if a == 0 else SIDE_AISLE) / 2 - 0.16
        for s in (-1, 1):
            p.box(c + s * w - 0.045, c + s * w + 0.045, near, far - 3, -0.01, 0.0012, "line")
    put(finish(p, M))

    p = Part("shell")
    p.box(-half, half, far, far + 0.2, 0, ROOF, "wall")
    for s in (-1, 1):
        p.box(s * half - 0.1, s * half + 0.1, near, far, 0, ROOF, "wall")
    n = int(2 * half / 0.24)
    for i in range(n):
        x = -half + i * 0.24
        p.box(x, x + 0.12, near, far, ROOF, ROOF + 0.07, "roof")
    p.box(-half, half, near, far, ROOF + 0.07, ROOF + 0.1, "roof")
    for i in range(FIRST_BAY, BAYS + 1, 3):
        y = (i + 0.5) * BAY_W + BAY_W / 2
        p.box(-half, half, y - 0.09, y + 0.09, ROOF - 0.55, ROOF, "roof", bevel=0.01)
        for a in range(-BLOCKS, BLOCKS):
            x = (aisle_x(a) + aisle_x(a + 1)) / 2
            p.box(x - 0.6, x + 0.6, y + 1.6, y + 6.6, ROOF - 0.03, ROOF - 0.02, "sky")
            # Cap the back, or light leaks onto the roof ribs
            p.box(x - 0.66, x + 0.66, y + 1.54, y + 6.66, ROOF - 0.018, ROOF - 0.004, "roof")
    put(finish(p, M))
    return M, lamp


def has_sign(bay):
    """Every second bay, so the signs don't hide each other from this low down."""
    return bay >= 1 and bay % 2 == 1


def aisle_x(a):
    """Center of an aisle: 0 is the main one, then 1, 2, 3 outward to either side."""
    if a == 0:
        return 0.0
    s = 1 if a > 0 else -1
    return s * (AISLE / 2 + abs(a) * BLOCK_W + (abs(a) - 0.5) * SIDE_AISLE)


def set_lamps(M, lamp, on):
    """Place every lamp, with the groups listed in `on` lit and their signs checked."""
    for ob in [o for o in bpy.data.objects if o.get("lamp")]:
        bpy.data.objects.remove(ob)
    lit_mesh, tick = lamp_mesh(M, True), tick_mesh(M)
    lights = {}
    for a in range(-BLOCKS, BLOCKS + 1):
        for i in range(FIRST_BAY, BAYS):
            # Bays beside the camera belong with the nearest group
            group = next(g for g, (main, lo, hi) in enumerate(GROUPS) if main == (a == 0) and lo <= max(0, i) <= hi)
            lit = group in on
            x, y = aisle_x(a), (i + 0.5) * BAY_W
            ob = put(lit_mesh if lit else lamp, x, y, LAMP_Z)
            ob["lamp"] = True
            if not lit:
                continue
            if a not in lights:
                light = bpy.data.lights.new("lamp", "AREA")
                light.shape, light.size, light.size_y = "RECTANGLE", 0.3, 1.8
                light.energy, light.color = 170 if a == 0 else 125, (1.0, 0.89, 0.74)
                lights[a] = light
            lo = bpy.data.objects.new("light", lights[a])
            lo.location = (x, y, LAMP_Z - 0.02)
            lo.visible_camera = False
            lo["lamp"] = True
            bpy.context.scene.collection.objects.link(lo)
            # Signs belong to the aisle their rack faces
            for side in ((-1, 1) if a == 0 else ((1,) if a > 0 else (-1,))):
                block = abs(a)
                if not has_sign(i) or block >= BLOCKS:
                    continue
                sx = side * (AISLE / 2 + block * (BLOCK_W + SIDE_AISLE) + DEPTH / 2 - 0.3)
                put(tick, sx, y, TOP + 0.02)["lamp"] = True


def camera():
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    # The lower the camera, the more level it looks, so the ceiling stays in view
    aim = HEIGHT - max(2.3, 6.3 - (11.2 - HEIGHT) * 1.05)
    if SHAPE == "wide":
        eye, look, fov = Vector((0, -3.2, HEIGHT)), Vector((0, 20, aim)), 68
    else:
        eye, look, fov = Vector((0, -5.5, HEIGHT)), Vector((0, 20, aim + 0.7)), 42
    cam.data.sensor_fit, cam.data.angle = "HORIZONTAL", math.radians(fov)
    cam.matrix_world = Matrix.Translation(eye) @ (look - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4()
    cam.data.clip_end = 400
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


def render(name, scale):
    scene = settings(scale, SAMPLES)
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.filepath = os.path.join(OUT, f"{SHAPE}_{name}.png")
    bpy.ops.render.render(write_still=True)


os.makedirs(OUT, exist_ok=True)
materials, lamp_off = build()
camera()
sky = next(n for n in materials["sky"].node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Emission Strength"]
daylight = sky.default_value
HAZE, NIGHT = (0.62, 0.6, 0.56), (0.35, 0.45, 0.58)
if WHAT == "base":
    set_lamps(materials, lamp_off, ())
    haze(materials.values(), NIGHT, 0.03)
    render("base", SCALE)
elif WHAT == "all":
    set_lamps(materials, lamp_off, range(len(GROUPS)))
    haze(materials.values(), HAZE, 0.2)
    render("all", SCALE)
elif WHAT == "ticks":
    set_lamps(materials, lamp_off, range(len(GROUPS)))
    for ob in [o for o in bpy.data.objects if o.type == "LIGHT"]:
        bpy.data.objects.remove(ob)
    for name, value in (("sky", 0), ("glow", 0), ("paint", 1)):
        shade = next(n for n in materials[name].node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        shade.inputs["Emission Strength"].default_value = value
        shade.inputs["Emission Color"].default_value = (1, 1, 1, 1)
    haze(materials.values(), HAZE, 0)
    render("ticks", SCALE)
elif WHAT == "blend":
    set_lamps(materials, lamp_off, range(len(GROUPS)))
    haze(materials.values(), HAZE, 0.2)
    scene = settings(SCALE, SAMPLES)
    scene.view_settings.view_transform = "AgX"
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "warehouse.blend"), compress=True)
else:
    sky.default_value = 0
    for g in range(len(GROUPS)) if WHAT == "lights" else [int(v) for v in WHAT.split(",")]:
        set_lamps(materials, lamp_off, (g,))
        # Each group brightens the haze by its share of the building
        main, first, last = GROUPS[g]
        share = (last - first + 1) / BAYS * (0.4 if main else 0.6)
        haze(materials.values(), HAZE, 0.17 * share)
        render(f"light_{g:02d}", SCALE * 0.5)
sky.default_value = daylight
