"""The C4IS scene: Spot walks and scans, a drone takes over, and its scans build up into the letters C4IS.
One continuous camera move, about 13 seconds.

    blender -b -P blender/render_c4is.py -- OUT_DIR [scale] [samples] [first] [last]

Scale 1 is 1920 x 1080. Frames already in OUT_DIR are skipped, so a stopped render picks up where it left off.
Use "blend" in place of the scale to save OUT_DIR/c4is.blend instead.

Units are meters. Spot walks along +Y, toward the letters. It is modeled on the lab's own Spot: garnet shell,
carbon legs, folded arm with a claw, a thermal camera under it, and a scanner on the back. No logos.
"""
import math
import os
import random
import sys

import bpy  # first: it makes the modules below importable
import bmesh
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "blender"))
from parts import Part, clear, lathe  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
OUT = os.path.abspath(args[0])
SAVE = len(args) > 1 and args[1] == "blend"
SCALE = float(args[1]) if len(args) > 1 and not SAVE else 1.0
SAMPLES = int(args[2]) if len(args) > 2 else 96
FPS, LENGTH = 30, 13.6
LAST = int(FPS * LENGTH)
START = int(args[3]) if len(args) > 3 else 1
STOP = int(args[4]) if len(args) > 4 else LAST

# ---------- timing, in seconds ----------
ORBIT = (2.3, 4.9)          # camera swings from Spot's front, along its side, to behind it
PASS = 4.7                  # the drone comes past the lens
CLOSE = (7.3, 9.1)          # close on the first slices
SCAN = (7.35, 12.0)         # slices stack up, slowly and then fast
WIDE = 12.2                 # camera has settled on the full view
SWAP = 8.3                  # out of sight, Spot moves to its place in front of the C

ROOM_X, ROOM_Y0, ROOM_Y1, ROOM_Z = 6.9, -22.0, 11.7, 3.7
LETTER_Y, LETTER_H, LETTER_D = 9.0, 2.5, 0.8
SPOT_X, SPOT_Y0, SPOT_V = -3.2, -10.6, 1.1
SPOT_END = Vector((-3.55, 6.2, 0))
CAMERA_END, LOOK_END = Vector((0.2, -2.5, 1.2)), Vector((0.0, 8.6, 1.36))
SLICE, FIRST_SLICE = 0.04, 0.24


def clamp(v): return min(1.0, max(0.0, v))
def smooth(v): v = clamp(v); return v * v * v * (v * (v * 6 - 15) + 10)
def mix(a, b, t): return a + (b - a) * t


def curve(keys, t):
    """A smooth path through (time, point) keys."""
    if t <= keys[0][0]: return Vector(keys[0][1])
    if t >= keys[-1][0]: return Vector(keys[-1][1])
    i = max(k for k in range(len(keys)) if keys[k][0] <= t)
    t0, t1 = keys[i][0], keys[i + 1][0]
    p0, p1 = Vector(keys[i][1]), Vector(keys[i + 1][1])

    def slope(k):
        if k in (0, len(keys) - 1): return Vector((0,) * len(p0))
        return (Vector(keys[k + 1][1]) - Vector(keys[k - 1][1])) / (keys[k + 1][0] - keys[k - 1][0])
    u, d = (t - t0) / (t1 - t0), t1 - t0
    return ((2 * u**3 - 3 * u**2 + 1) * p0 + (u**3 - 2 * u**2 + u) * d * slope(i)
            + (-2 * u**3 + 3 * u**2) * p1 + (u**3 - u**2) * d * slope(i + 1))


# ---------- materials ----------
def surface(name, color, rough=0.5, metal=0.0, coat=0.0, glow=0.0, weave=0.0, noise=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = 0.12
    b.inputs["Emission Color"].default_value = (*color, 1)
    b.inputs["Emission Strength"].default_value = glow
    where = nt.nodes.new("ShaderNodeTexCoord").outputs["Object"]
    if weave:
        # Carbon fiber: a fine check of two darks
        t = nt.nodes.new("ShaderNodeTexChecker")
        t.inputs["Scale"].default_value = weave
        t.inputs["Color1"].default_value = (*(c * 0.45 for c in color), 1)
        t.inputs["Color2"].default_value = (*(c * 2.1 for c in color), 1)
        nt.links.new(where, t.inputs["Vector"])
        nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
    if noise:
        t = nt.nodes.new("ShaderNodeTexNoise")
        t.inputs["Scale"].default_value, t.inputs["Detail"].default_value = 1.6, 9
        r = nt.nodes.new("ShaderNodeMapRange")
        r.inputs["From Min"].default_value, r.inputs["From Max"].default_value = 0.3, 0.7
        r.inputs["To Min"].default_value, r.inputs["To Max"].default_value = rough - noise, rough + noise
        nt.links.new(where, t.inputs["Vector"])
        nt.links.new(t.outputs[0], r.inputs["Value"])
        nt.links.new(r.outputs[0], b.inputs["Roughness"])
    return m


def dot_material(name, tone, fades=False):
    """Scan points: plain light gray, a little dimmer with distance. Points that fade out only add light."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out, em = nt.nodes.new("ShaderNodeOutputMaterial"), nt.nodes.new("ShaderNodeEmission")
    far, fade, power = nt.nodes.new("ShaderNodeCameraData"), nt.nodes.new("ShaderNodeMapRange"), nt.nodes.new("ShaderNodeMath")
    fade.inputs["From Min"].default_value, fade.inputs["From Max"].default_value = 4, 24
    fade.inputs["To Min"].default_value, fade.inputs["To Max"].default_value = 1, 0.45
    power.operation, power.name = "MULTIPLY", "power"
    em.inputs["Color"].default_value = (0.93, 0.95, 1.0, 1)
    nt.links.new(far.outputs["View Distance"], fade.inputs["Value"])
    nt.links.new(fade.outputs[0], power.inputs[0])
    nt.links.new(power.outputs[0], em.inputs["Strength"])
    if fades:
        see, add = nt.nodes.new("ShaderNodeBsdfTransparent"), nt.nodes.new("ShaderNodeAddShader")
        nt.links.new(see.outputs[0], add.inputs[0])
        nt.links.new(em.outputs[0], add.inputs[1])
        nt.links.new(add.outputs[0], out.inputs["Surface"])
    else:
        nt.links.new(em.outputs[0], out.inputs["Surface"])
    power.inputs[1].default_value = tone
    return m


def finish(p, mats, parent=None):
    me = bpy.data.meshes.new(p.name)
    bmesh.ops.recalc_face_normals(p.bm, faces=p.bm.faces)
    for f in p.bm.faces:
        f.smooth = True
    for e in p.bm.edges:
        e.smooth = len(e.link_faces) == 2 and e.calc_face_angle(0) < math.radians(38)
    p.bm.to_mesh(me)
    p.bm.free()
    for m in p.mats:
        me.materials.append(mats[m])
    ob = bpy.data.objects.new(p.name, me)
    bpy.context.scene.collection.objects.link(ob)
    mod = ob.modifiers.new("Normals", "WEIGHTED_NORMAL")
    mod.keep_sharp = True
    if parent:
        ob.parent = parent
    return ob


def empty(name, parent=None):
    ob = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = parent
    return ob


class Turned:
    """Shapes built inside this block are moved by a matrix. Lets upright shapes be laid on their side."""

    def __init__(self, part, matrix):
        self.part, self.matrix = part, matrix

    def __enter__(self):
        self.before = set(self.part.bm.verts)

    def __exit__(self, *_):
        for v in self.part.bm.verts:
            if v not in self.before:
                v.co = self.matrix @ v.co


def at(x, y, z): return Matrix.Translation((x, y, z))


FACE_FRONT = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))    # drawn in X and Z, built toward +Y
FACE_SIDE = Matrix(((0, 0, 1, 0), (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1)))     # drawn in Y and Z, built toward +X


# ---------- the robots ----------
HIP_Y, HIP_X, HIP_Z, THIGH, SHIN = 0.3, 0.115, 0.55, 0.33, 0.35
LEG_X = 0.185


def build_spot(M):
    """Forward is +Y."""
    root = empty("spot")
    p = Part("spot_body")
    # Chassis: garnet shell over a dark tray, with yellow grips
    p.box(-0.105, 0.105, -0.44, 0.40, HIP_Z - 0.075, HIP_Z + 0.0, "black", bevel=0.01, corner=0.03)
    p.box(-0.118, 0.118, -0.45, 0.41, HIP_Z - 0.02, HIP_Z + 0.075, "garnet", bevel=0.022, corner=0.04)
    for s in (-1, 1):
        for y in (-0.36, 0.0):
            for k in range(3):
                p.box(s * 0.119 - 0.004, s * 0.119 + 0.004, y + k * 0.034, y + 0.02 + k * 0.034, HIP_Z + 0.012, HIP_Z + 0.05, "black", corner=0.003)
            with Turned(p, at(s * 0.1165, 0, 0) @ FACE_SIDE):
                p.box(y - 0.016, y + 0.106, HIP_Z + 0.003, HIP_Z + 0.059, -0.0035, 0.0035, "yellow", corner=0.01)
    # Tail
    with Turned(p, at(0, -0.45, 0) @ FACE_FRONT @ Matrix.Scale(-1, 4, (0, 0, 1))):
        p.box(-0.1, 0.1, HIP_Z - 0.06, HIP_Z + 0.07, 0, 0.05, "garnet", bevel=0.015, corner=0.025)
        p.box(-0.07, 0.07, HIP_Z - 0.04, HIP_Z + 0.04, 0.05, 0.056, "black", corner=0.01)
    # Face: a garnet frame around a dark grille edged in yellow, cameras, and the green status light
    with Turned(p, at(0, 0.40, 0) @ FACE_FRONT):
        p.box(-0.125, 0.125, HIP_Z - 0.125, HIP_Z + 0.095, 0, 0.085, "garnet", bevel=0.018, corner=0.03)
        p.box(-0.02, 0.098, HIP_Z - 0.095, HIP_Z + 0.068, 0.085, 0.0885, "yellow", bevel=0.001, corner=0.018)
        p.box(-0.011, 0.089, HIP_Z - 0.086, HIP_Z + 0.059, 0.0885, 0.091, "black", corner=0.012)
        for k in range(8):
            z = HIP_Z - 0.076 + k * 0.0175
            p.box(-0.004, 0.044, z, z + 0.008, 0.091, 0.0935, "rubber", corner=0.003)
        for k in range(4):
            p.disc(0.067, HIP_Z - 0.066 + k * 0.035, 0.0125, 0.09, 0.097, "black", bevel=0.002, n=24)
            p.disc(0.067, HIP_Z - 0.066 + k * 0.035, 0.0085, 0.097, 0.0982, "glass", n=20)
        p.box(-0.082, -0.071, HIP_Z - 0.045, HIP_Z + 0.02, 0.085, 0.0875, "green", corner=0.004)
    # Hip motors
    for y in (-HIP_Y, HIP_Y):
        with Turned(p, FACE_SIDE):
            for s in (-1, 1):
                a, b = sorted((s * 0.09, s * (LEG_X - 0.03)))
                p.disc(y, HIP_Z, 0.062, a, b, "black", bevel=0.006, n=36)
                p.disc(y, HIP_Z, 0.052, a - 0.004, b + 0.012, "metal", n=36)
    # Payload rail, computer and cables
    p.box(-0.09, 0.09, -0.4, 0.3, HIP_Z + 0.075, HIP_Z + 0.09, "black", bevel=0.003, corner=0.008)
    p.box(-0.082, 0.082, -0.17, 0.02, HIP_Z + 0.09, HIP_Z + 0.135, "black", bevel=0.008, corner=0.012)
    p.box(-0.06, 0.06, -0.155, -0.02, HIP_Z + 0.135, HIP_Z + 0.142, "rubber", corner=0.008)
    # Scanner on the back, inside its guard
    sy, sz = -0.31, HIP_Z + 0.09
    p.disc(0, sy, 0.078, sz, sz + 0.035, "black", bevel=0.006, n=40)
    lathe(p, 0, sy, [(0.05, sz + 0.035, "metal"), (0.051, sz + 0.05, "metal"), (0.051, sz + 0.052, "glass"), (0.051, sz + 0.1, "glass"),
                     (0.051, sz + 0.102, "metal"), (0.05, sz + 0.118, "metal")], n=40)
    p.disc(0, sy, 0.08, sz + 0.128, sz + 0.175, "black", bevel=0.014, n=40)
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        p.tube([(0.07 * math.cos(a), sy + 0.07 * math.sin(a), sz + 0.03), (0.07 * math.cos(a), sy + 0.07 * math.sin(a), sz + 0.135)], 0.006, "black")
    # Arm, folded: a turret at the front, the upper arm lying back to the elbow
    ty, tz = 0.2, HIP_Z + 0.09
    p.disc(0, ty, 0.085, tz, tz + 0.03, "black", bevel=0.006, n=40)
    p.disc(0, ty, 0.07, tz + 0.03, tz + 0.05, "garnet", bevel=0.005, n=40)
    p.box(-0.045, 0.045, ty - 0.055, ty + 0.055, tz + 0.05, tz + 0.12, "black", bevel=0.012, corner=0.02)
    with Turned(p, at(0, ty, tz + 0.11) @ FACE_SIDE):
        p.disc(0, 0, 0.062, -0.1, 0.1, "black", bevel=0.01, n=48)
        for s in (-1, 1):
            for r in (0.05, 0.036, 0.022):
                a, b = sorted((s * 0.098, s * 0.1035))
                p.disc(0, 0, r, a, b, "rubber" if r != 0.036 else "black", bevel=0.0015, n=40)
    p.tube([(0.055, ty - 0.03, tz + 0.11), (0.055, -0.13, tz + 0.125)], 0.031, "garnet", n=24)
    p.tube([(-0.055, ty - 0.03, tz + 0.11), (-0.055, -0.13, tz + 0.125)], 0.012, "black", n=16)
    with Turned(p, at(0, -0.14, tz + 0.15) @ FACE_SIDE):
        p.disc(0, 0, 0.052, -0.062, 0.062, "black", bevel=0.008, n=40)
    for x, lift in ((0.09, 0.07), (-0.088, 0.055)):
        p.tube([(x * (1 + 0.25 * math.sin(math.pi * u)), mix(-0.12, 0.26, u), tz + 0.03 + lift * math.sin(math.pi * u) + 0.05 * u)
                for u in (i / 18 for i in range(19))], 0.008, "rubber", n=10)
    finish(p, M, root)

    # Forearm, claw and thermal camera, hinged at the elbow so the "head" can look up
    head = empty("head", root)
    head.location = (0, -0.14, tz + 0.15)
    p = Part("spot_head")
    along = at(0, 0, 0.045) @ Matrix(((0, 1, 0, 0), (0, 0, 1, 0), (1, 0, 0, 0), (0, 0, 0, 1)))     # turned shapes run along +Y
    with Turned(p, along):
        lathe(p, 0, 0, [(0.03, -0.045, "black"), (0.046, -0.035, "black"), (0.048, 0.02, "black"), (0.046, 0.022, "garnet"), (0.047, 0.2, "garnet"),
                        (0.045, 0.202, "black"), (0.045, 0.215, "black"), (0.048, 0.217, "garnet"), (0.05, 0.3, "garnet"), (0.053, 0.302, "black"),
                        (0.053, 0.35, "black"), (0.05, 0.352, "metal"), (0.05, 0.36, "metal"), (0.052, 0.362, "black"), (0.05, 0.41, "black")], n=40)
    # Upper jaw, a garnet beak with worn yellow edges, and the dark lower jaw
    with Turned(p, at(-0.05, 0, 0.045) @ FACE_SIDE):
        jaw = [(0.39, -0.012), (0.66, -0.055), (0.675, -0.035), (0.655, 0.0), (0.56, 0.05), (0.43, 0.058), (0.39, 0.045)]
        p.prism(jaw, 0, 0.1, "garnet", bevel=0.01)
        p.prism([(0.40, -0.020), (0.655, -0.062), (0.66, -0.056), (0.40, -0.012)], 0.004, 0.096, "yellow")
        p.prism([(0.40, -0.05), (0.62, -0.088), (0.64, -0.08), (0.63, -0.068), (0.41, -0.026)], 0.008, 0.092, "black", bevel=0.005)
    for s in (-1, 1):
        with Turned(p, at(s * 0.055, 0.41, 0.02) @ FACE_SIDE):
            p.disc(0, 0, 0.034, -0.007, 0.007, "black", bevel=0.003, n=32)
            p.disc(0, 0, 0.014, -0.009, 0.009, "metal", n=20)
    # Thermal camera slung under the claw
    with Turned(p, at(0, 0, -0.075) @ Matrix(((0, 1, 0, 0), (0, 0, 1, 0), (1, 0, 0, 0), (0, 0, 0, 1)))):
        lathe(p, 0, 0, [(0.036, 0.395, "black"), (0.04, 0.4, "black"), (0.04, 0.47, "black"), (0.046, 0.475, "black"), (0.048, 0.5, "rubber"),
                        (0.046, 0.53, "black"), (0.049, 0.535, "black"), (0.049, 0.57, "black"), (0.044, 0.576, "metal"), (0.036, 0.574, "black"),
                        (0.034, 0.556, "black"), (0.032, 0.555, "lens"), (0.018, 0.561, "lens"), (0.004, 0.563, "lens")], n=44)
    p.box(-0.028, 0.028, 0.4, 0.46, -0.05, 0.0, "black", bevel=0.004, corner=0.006)
    p.tube([(0.05, 0.02 + 0.4 * u, 0.0 - 0.075 * math.sin(math.pi * u * 0.75)) for u in (i / 14 for i in range(15))], 0.007, "rubber", n=10)
    finish(p, M, head)

    legs = []
    for sy_ in (1, -1):
        for sx in (1, -1):
            thigh, shin = Part("thigh"), Part("shin")
            # Drawn along +X, then hung down -Z with its thickness across the robot
            hang = Matrix(((0, 0, 1, 0), (0, 1, 0, 0), (-1, 0, 0, 0), (0, 0, 0, 1)))
            for flip in (1, -1):
                with Turned(thigh, Matrix.Scale(flip, 4, (1, 0, 0)) @ hang):
                    thigh.hull(0, 0.07, THIGH, 0.041, 0, 0.037, "carbon", bevel=0.017)
                    thigh.disc(0, 0, 0.05, 0.036, 0.043, "black", bevel=0.004, n=36)
                    thigh.disc(0, 0, 0.03, 0.043, 0.046, "rubber", bevel=0.002, n=30)
                    thigh.disc(THIGH, 0, 0.027, 0.036, 0.042, "black", bevel=0.003, n=28)
                    thigh.disc(THIGH, 0, 0.009, 0.042, 0.044, "metal", n=16)
            thigh.box(-0.022, 0.022, 0.034, 0.045, -THIGH - 0.012, -THIGH + 0.022, "yellow", bevel=0.003, corner=0.004)
            # The lower leg is slim and slightly bowed, with a rubber ball for a foot
            n = 16
            rings = []
            for i in range(n + 1):
                u = i / n
                w, d = mix(0.02, 0.012, u), mix(0.03, 0.0165, min(1, u * 1.6)) + 0.004 * max(0, u - 0.8) * 5
                c = Vector((0, 0.02 * math.sin(math.pi * u), -SHIN * u))
                rings.append([shin.bm.verts.new(c + Vector((w * math.cos(a), d * math.sin(a), 0))) for a in (2 * math.pi * k / 20 for k in range(20))])
            black = shin.slot("satin")
            for a, b in zip(rings, rings[1:]):
                for k in range(20):
                    shin.bm.faces.new((a[k], a[(k + 1) % 20], b[(k + 1) % 20], b[k])).material_index = black
            shin.bm.faces.new(rings[0]).material_index = black
            shin.bm.faces.new(rings[-1][::-1]).material_index = black
            with Turned(shin, at(0, 0, -SHIN) @ FACE_SIDE):
                shin.disc(0, 0, 0.03, -0.017, 0.017, "rubber", bevel=0.008, n=36)
                for k in range(12):
                    a = 2 * math.pi * k / 12
                    c, d = math.cos(a), math.sin(a)
                    shin.prism([(0.027 * c + 0.0035 * d, 0.027 * d - 0.0035 * c), (0.033 * c + 0.003 * d, 0.033 * d - 0.003 * c),
                                (0.033 * c - 0.003 * d, 0.033 * d + 0.003 * c), (0.027 * c - 0.0035 * d, 0.027 * d + 0.0035 * c)], -0.014, 0.014, "rubber")
            # Small yellow warning triangle on the outside
            with Turned(shin, at(sx * 0.0195, 0.006, -0.075) @ FACE_SIDE):
                a, b = sorted((0, sx * 0.0016))
                shin.prism([(-0.011, -0.009), (0.011, -0.009), (0, 0.011)], a, b, "yellow")
            legs.append((sx, sy_, finish(thigh, M, root), finish(shin, M, root)))
    return root, head, legs


def walk_y(t): return SPOT_Y0 + SPOT_V * t


def spot_place(t):
    """Position and heading. Heading 0 faces the letters."""
    if t < SWAP:
        return Vector((SPOT_X, walk_y(t), 0)), 0.0
    to = CAMERA_END - SPOT_END
    return SPOT_END.copy(), math.atan2(-to.x, to.y) + 0.2


def set_leg(thigh, shin, sx, sy, foot_y, foot_z, key):
    """Bend one leg so its foot lands at a point, given relative to the hip."""
    d = min(math.hypot(foot_y, foot_z), THIGH + SHIN - 0.002)
    aim = math.atan2(foot_y, -foot_z)
    a = aim - math.acos((THIGH**2 + d * d - SHIN**2) / (2 * THIGH * d))   # knees point back, as on the real robot
    ky, kz = THIGH * math.sin(a), -THIGH * math.cos(a)
    k = d / math.hypot(foot_y, foot_z)
    b = math.atan2(foot_y * k - ky, -(foot_z * k - kz))
    thigh.matrix_local = at(sx * LEG_X, sy * HIP_Y, HIP_Z) @ Matrix.Rotation(a, 4, "X")
    shin.matrix_local = at(sx * LEG_X, sy * HIP_Y + ky, HIP_Z + kz) @ Matrix.Rotation(b, 4, "X")
    key(thigh)
    key(shin)


def pose_spot(root, head, legs, t, key):
    period, lift, sole = 0.58, 0.085, 0.032
    p, heading = spot_place(t)
    if t < SWAP:
        bob = 0.007 * math.sin(4 * math.pi * t / period)
        root.matrix_world = at(p.x, p.y, bob) @ Matrix.Rotation(0.013 * math.sin(2 * math.pi * t / period), 4, "Y")
        for sx, sy, thigh, shin in legs:
            # Diagonal pairs step together. A planted foot stays exactly where it landed.
            shift = 0.5 if sx * sy < 0 else 0
            phase = t / period + shift
            u, start = phase % 1, (math.floor(phase) - shift) * period
            here, after = (walk_y(s + period / 4) + sy * HIP_Y - 0.03 for s in (start, start + period))
            w = max(0, (u - 0.5) * 2)
            set_leg(thigh, shin, sx, sy, mix(here, after, smooth(w)) - (p.y + sy * HIP_Y), sole + lift * math.sin(math.pi * w) - (HIP_Z + bob), key)
        nod = 0.012 * math.sin(4 * math.pi * t / period + 0.8)
    else:
        # Standing by the C. It leans back a touch and lifts its head as the camera arrives.
        up = smooth((t - 11.2) / 1.5)
        tilt = 0.05 + 0.07 * up
        bob = 0.004 * math.sin(t * 2.2)
        turn = at(0, 0, HIP_Z) @ Matrix.Rotation(tilt, 4, "X") @ at(0, 0, -HIP_Z)
        root.matrix_world = at(p.x, p.y, bob) @ Matrix.Rotation(heading, 4, "Z") @ turn
        back = turn.inverted()
        for sx, sy, thigh, shin in legs:
            foot = back @ Vector((sx * LEG_X, sy * (HIP_Y + 0.02) - 0.02, sole - bob))
            set_leg(thigh, shin, sx, sy, foot.y - sy * HIP_Y, foot.z - HIP_Z, key)
        nod = mix(-0.12, 0.16, up)
    key(root)
    head.matrix_local = at(0, -0.14, HIP_Z + 0.24) @ Matrix.Rotation(nod, 4, "X")
    key(head)


def build_drone(M):
    """A faceted body on four carbon arms, like the Caelus render. Forward is +Y."""
    root = empty("drone")
    p = Part("drone_body")
    ring = lambda w, l, z, dy=0.0: [p.bm.verts.new((w * math.cos(a), l * math.sin(a) + dy, z)) for a in (math.pi / 4 * i + math.pi / 8 for i in range(8))]
    rings = [ring(0.085, 0.125, -0.058), ring(0.13, 0.2, -0.022), ring(0.142, 0.22, 0.012), ring(0.128, 0.2, 0.038), ring(0.062, 0.1, 0.086, -0.02)]
    s = p.slot("shell")
    for a, b in zip(rings, rings[1:]):
        for i in range(8):
            p.bm.faces.new((a[i], a[(i + 1) % 8], b[(i + 1) % 8], b[i])).material_index = s
    p.bm.faces.new(rings[-1]).material_index = s
    p.bm.faces.new(rings[0][::-1]).material_index = p.slot("black")
    p.box(-0.055, 0.055, -0.075, 0.095, -0.075, -0.055, "black", bevel=0.004, corner=0.012)
    lathe(p, 0, 0.02, [(0.044, -0.078, "metal"), (0.045, -0.082, "metal"), (0.045, -0.084, "glass"), (0.045, -0.116, "glass"), (0.045, -0.118, "metal"),
                       (0.042, -0.128, "metal")][::-1], n=40)
    p.tube([(0, -0.1, 0.07), (0, -0.13, 0.17)], 0.004, "black", n=10)
    props = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            hx, hy = sx * 0.33, sy * 0.33
            p.tube([(sx * 0.07, sy * 0.09, 0.0), (hx, hy, 0.0)], 0.0125, "carbon", n=20)
            p.disc(sx * 0.105, sy * 0.125, 0.026, -0.018, 0.018, "black", bevel=0.004, n=28)
            lathe(p, hx, hy, [(0.02, -0.03, "black"), (0.024, -0.024, "black"), (0.024, 0.012, "black"), (0.022, 0.014, "metal"), (0.024, 0.017, "metal"),
                              (0.024, 0.036, "metal"), (0.018, 0.042, "metal"), (0.006, 0.043, "black"), (0.005, 0.062, "metal")], n=32)
            p.disc(hx, hy, 0.006, -0.036, -0.03, "red" if sy < 0 else "white", bevel=0.002, n=16)
            p.tube([(hx * 0.62, hy * 0.62, -0.005), (hx * 0.74, hy * 0.74, -0.175)], 0.0055, "carbon", n=12)
            p.disc(hx * 0.74, hy * 0.74, 0.009, -0.182, -0.168, "rubber", bevel=0.003, n=16)
            blade = Part("prop")
            for k in range(3):
                a = 2 * math.pi * k / 3
                c, d = math.cos(a), math.sin(a)
                pts = [(0.008, -0.008), (0.05, -0.017), (0.1, -0.018), (0.155, -0.011), (0.176, 0.0), (0.15, 0.009), (0.08, 0.012), (0.008, 0.008)]
                blade.prism([(c * u - d * v, d * u + c * v) for u, v in pts], 0.05, 0.0535, "satin", bevel=0.001)
            blade.disc(0, 0, 0.011, 0.044, 0.062, "metal", bevel=0.003, n=20)
            props.append((finish(blade, M, root), hx, hy, sx * sy))
    ob = finish(p, M, root)
    edge = ob.modifiers.new("Edges", "BEVEL")
    edge.width, edge.segments, edge.limit_method, edge.angle_limit = 0.0025, 2, "ANGLE", math.radians(20)
    return root, props


# The drone: past the lens, on to the curve of the C, then up and away to the top right
DRONE = [(PASS - 1.0, (-1.6, -11.0, 2.3)), (PASS + 0.05, (-2.62, -6.2, 1.48)), (6.0, (-3.3, 1.6, 0.95)), (6.9, (-3.2, 7.0, 0.4)),
         (7.6, (-3.2, 7.75, 0.34)), (9.1, (-3.17, 7.7, 0.38)), (10.2, (-1.7, 5.9, 1.4)), (11.3, (1.4, 4.0, 2.35)), (12.3, (2.7, 3.2, 2.62)),
         (14.0, (2.74, 3.2, 2.66))]


def pose_drone(root, props, t, key):
    p = curve(DRONE, t)
    v = (curve(DRONE, t + 0.05) - curve(DRONE, t - 0.05)) / 0.1
    a = (curve(DRONE, t + 0.12) - 2 * p + curve(DRONE, t - 0.12)) / 0.0144
    p.z += 0.012 * math.sin(t * 3.1)
    p.x += 0.01 * math.sin(t * 2.3)
    lean = lambda s, f: max(-0.42, min(0.42, s * 0.05 + f * 0.04))
    yaw = -0.35 * smooth((t - 9.6) / 1.6)
    root.matrix_world = at(*p) @ Matrix.Rotation(lean(v.x, a.x), 4, "Y") @ Matrix.Rotation(-lean(v.y, a.y), 4, "X") @ Matrix.Rotation(yaw, 4, "Z")
    key(root)
    for ob, x, y, way in props:
        ob.matrix_local = at(x, y, 0) @ Matrix.Rotation(way * t * FPS * 2 * math.pi * 0.31, 4, "Z")
        key(ob)


# ---------- the room and what the scans see ----------
def build_letters(M):
    cu = bpy.data.curves.new("letters", "FONT")
    cu.body, cu.align_x, cu.extrude, cu.resolution_u = "C4IS", "CENTER", 0.5, 24
    for name in ("C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(name):
            cu.font = bpy.data.fonts.load(name)
            break
    cu.space_character = 1.1
    tmp = bpy.data.objects.new("tmp", cu)
    bpy.context.scene.collection.objects.link(tmp)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp)
    zs = [v.co.y for v in me.vertices]
    k = LETTER_H / (max(zs) - min(zs))
    me.transform(Matrix.Translation((0, LETTER_Y, 0)) @ Matrix.Rotation(math.pi / 2, 4, "X") @ Matrix.Diagonal((k, k, LETTER_D, 1))
                 @ Matrix.Translation((0, -min(zs), 0)))
    me.materials.clear()
    me.materials.append(M["void"])
    ob = bpy.data.objects.new("letters", me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def build_room(M):
    p = Part("room")
    p.box(-ROOM_X, ROOM_X, ROOM_Y0, ROOM_Y1, -0.2, 0, "floor")
    p.box(-ROOM_X - 0.2, -ROOM_X, ROOM_Y0, ROOM_Y1, 0, ROOM_Z, "void")
    p.box(ROOM_X, ROOM_X + 0.2, ROOM_Y0, ROOM_Y1, 0, ROOM_Z, "void")
    p.box(-ROOM_X, ROOM_X, ROOM_Y1, ROOM_Y1 + 0.2, 0, ROOM_Z, "void")
    # Something for the scans to find besides flat walls
    for x in (-5.0, 0, 5.0):
        p.box(x - 0.25, x + 0.25, ROOM_Y1 - 0.5, ROOM_Y1, 0, ROOM_Z, "void")
    for s in (-1, 1):
        for y in (-1.5, 3.5, 8.5):
            p.box(s * ROOM_X - (0.45 if s > 0 else 0), s * ROOM_X + (0.45 if s < 0 else 0), y - 0.25, y + 0.25, 0, ROOM_Z, "void")
    for x, y, w, h in ((-6.1, 5.6, 0.8, 0.8), (-5.7, 6.4, 0.5, 0.45), (5.8, 7.4, 0.85, 1.0), (6.15, 6.3, 0.6, 0.6)):
        p.box(x - w / 2, x + w / 2, y - w / 2, y + w / 2, 0, h, "void")
    return finish(p, M)


def tree_of(obs):
    verts, faces = [], []
    for ob in obs:
        n = len(verts)
        verts += [ob.matrix_world @ v.co for v in ob.data.vertices]
        faces += [[n + i for i in f.vertices] for f in ob.data.polygons]
    return BVHTree.FromPolygons(verts, faces)


def dots(name, points, size, mat):
    """A cloud of tiny spheres."""
    pc = bpy.data.pointclouds.new(name)
    pc.resize(len(points))
    place = pc.attributes.get("position") or pc.attributes.new("position", "FLOAT_VECTOR", "POINT")
    place.data.foreach_set("vector", np.array(points, dtype=np.float32).ravel())
    radius = pc.attributes.get("radius") or pc.attributes.new("radius", "FLOAT", "POINT")
    radius.data.foreach_set("value", np.full(len(points), size, dtype=np.float32))
    pc.materials.append(mat)
    ob = bpy.data.objects.new(name, pc)
    ob.visible_shadow = ob.visible_diffuse = False
    bpy.context.scene.collection.objects.link(ob)
    return ob


def show(ob, start, stop=None):
    for frame, hidden in ((0, True), (start * FPS + 1, False)) + (((stop * FPS + 1, True),) if stop else ()):
        ob.hide_render = ob.hide_viewport = hidden
        ob.keyframe_insert("hide_render", frame=frame)
        ob.keyframe_insert("hide_viewport", frame=frame)


def flash(mat, keys):
    level = mat.node_tree.nodes["power"].inputs[1]
    for t, value in keys:
        level.default_value = value
        level.keyframe_insert("default_value", frame=t * FPS + 1)


def build_slices(tree, letters, rng):
    """Flat scans, one height at a time, from a drone that sees the room from a few places."""
    count = int((ROOM_Z - 0.1 - FIRST_SLICE) / SLICE)
    heights = [(mix(SCAN[0], SCAN[1], (k / (count - 1)) ** 0.42), FIRST_SLICE + k * SLICE) for k in range(count)]
    # The strip below the first scan fills in as the camera starts to leave
    heights += [(CLOSE[1] + 0.15 + 0.07 * k, FIRST_SLICE - (k + 1) * SLICE) for k in range(5)]
    for n, (when, z) in enumerate(heights):
        front, rest = [], []
        for ox, oy in ((-3.1, 7.3), (0.0, 5.5), (3.1, 6.5)):
            for i in range(1000):
                a = 2 * math.pi * (i + rng.random()) / 1000
                hit, _, _, _ = tree.ray_cast(Vector((ox, oy, z)), Vector((math.cos(a), math.sin(a), 0)), 40)
                if hit is None or rng.random() > 0.95:
                    continue
                on_letter = abs(hit.x) < letters and LETTER_Y - LETTER_D / 2 - 0.02 < hit.y < LETTER_Y + LETTER_D / 2 + 0.02
                (front if on_letter else rest).append(hit + Vector((rng.gauss(0, 0.004), rng.gauss(0, 0.004), rng.gauss(0, 0.0025))))
        for kind, pts, tone in (("letters", front, 1.0), ("room", rest, 0.34)):
            m = dot_material(f"{kind}_{n}", tone)
            show(dots(f"{kind}_{n}", pts, 0.0043 if kind == "letters" else 0.0045, m), when)
            flash(m, ((when, tone * 3.2), (when + 0.5, tone)))


def build_rings(tree, rng):
    """What Spot's own scanner sees: rings on the floor, left behind for a moment as it walks."""
    for step in range(int(6.2 / 0.4)):
        t = 0.1 + step * 0.4
        eye, pts = Vector((SPOT_X, walk_y(t) - 0.31, 0.72)), []
        for ring in range(10):
            down = math.radians(8.0 + ring * 4.0)
            for i in range(1100):
                a = 2 * math.pi * (i + rng.random()) / 1100
                d = Vector((math.cos(a) * math.cos(down), math.sin(a) * math.cos(down), -math.sin(down)))
                hit, _, _, dist = tree.ray_cast(eye, d, 5.6)
                if hit is not None and dist > 0.85 and rng.random() < 0.9:
                    pts.append(hit)
        m = dot_material(f"ring_{step}", 0.0, fades=True)
        show(dots(f"ring_{step}", pts, 0.0038, m), t, t + 1.5)
        flash(m, ((t, 1.1), (t + 0.25, 0.5), (t + 1.5, 0.0)))
    # Its last scan stays, so the finished picture has a floor
    p, heading = spot_place(LENGTH)
    eye = p + Matrix.Rotation(heading, 3, "Z") @ Vector((0, -0.31, 0.72))
    for ring in range(20):
        down, pts = math.radians(2.6 + 0.85 * ring + 0.085 * ring * ring), []
        count = 5200
        for i in range(count):
            a = 2 * math.pi * (i + rng.random()) / count
            d = Vector((math.cos(a) * math.cos(down), math.sin(a) * math.cos(down), -math.sin(down)))
            hit, _, _, dist = tree.ray_cast(eye, d, 30)
            if hit is not None and hit.z < 0.02 and dist > 0.8 and rng.random() < 0.9:
                pts.append(hit)
        when = 11.0 + (19 - ring) * 0.045
        m = dot_material(f"floor_{ring}", 0.34)
        show(dots(f"floor_{ring}", pts, 0.0055, m), when)
        flash(m, ((when, 1.3), (when + 0.4, 0.34)))


# ---------- the camera ----------
def camera_at(t):
    """Position, target, lens and focus. One take from start to finish."""
    body = Vector((SPOT_X, walk_y(t), 0.6))
    # Around Spot: ahead of it, along its right side, then behind
    u = smooth((t - ORBIT[0]) / (ORBIT[1] - ORBIT[0]))
    angle = mix(math.radians(80), math.radians(-88), u)
    radius = mix(mix(2.75, 1.95, smooth(t / 2.6)), 2.5, u)
    around = body + Vector((math.cos(angle) * radius, math.sin(angle) * radius, mix(-0.24, 0.82, u)))
    look_spot = body + Vector((0, mix(0.05, 0.9, u), mix(0.03, 0.12, u)))

    # Latch on to the drone as it goes by, and fall in behind it
    drone = curve(DRONE, t)
    chase = drone + curve([(PASS, (0.5, -2.3, 0.3)), (6.1, (0.4, -1.5, 0.28)), (7.0, (0.8, -1.3, 0.2))], t)
    ahead = drone + curve([(PASS, (0, 1.2, 0)), (6.4, (0, 1.0, -0.02)), (7.0, (0.1, 1.0, -0.05))], t)
    v = smooth((t - PASS + 0.15) / 1.15)
    eye, look = around.lerp(chase, v), look_spot.lerp(ahead, v)

    # In close, with the drone off to the side, so the line of points is what you watch
    c = smooth((t - 6.5) / 1.1)
    creep = 0.07 * (t - 7.6)
    eye = eye.lerp(Vector((-2.12 - creep, 7.2 + creep * 0.6, 0.38)), c)
    look = look.lerp(Vector((-2.84, 8.6, 0.29)), c)

    # Pull all the way back
    w = smooth((t - CLOSE[1] + 0.05) / (WIDE - CLOSE[1]))
    eye = eye.lerp(CAMERA_END - Vector((0, 0.18 * max(0, t - WIDE), 0)), w)
    look = look.lerp(LOOK_END, smooth((t - CLOSE[1] + 0.05) / (WIDE - CLOSE[1]) * 1.12))
    lens = mix(mix(32, 36, c), 29, w)

    near = mix(mix((body - eye).length, (drone - eye).length, v), (Vector((-2.84, 8.6, 0.27)) - eye).length, c)
    focus = mix(near, (SPOT_END + Vector((0, 0, 0.6)) - eye).length, smooth((t - 10.4) / 1.4))
    return eye, look, lens, focus, mix(mix(4.0, 2.2, c), 8.0, w)


# ---------- put it together ----------
def main():
    clear()
    rng = random.Random(4)
    M = {
        "garnet": surface("garnet", (0.19, 0.012, 0.02), 0.36, coat=0.35),
        "carbon": surface("carbon", (0.016, 0.016, 0.018), 0.38, coat=0.7, weave=170),
        "black": surface("black", (0.016, 0.016, 0.017), 0.42), "satin": surface("satin", (0.02, 0.02, 0.022), 0.3, coat=0.2),
        "rubber": surface("rubber", (0.01, 0.01, 0.01), 0.75), "metal": surface("metal", (0.42, 0.42, 0.43), 0.28, metal=1.0),
        "yellow": surface("yellow", (0.72, 0.4, 0.02), 0.45), "glass": surface("glass", (0.012, 0.012, 0.016), 0.06, coat=1.0),
        "lens": surface("lens", (0.015, 0.09, 0.1), 0.05, metal=0.6, coat=1.0), "green": surface("green", (0.12, 0.85, 0.2), 0.4, glow=1.6),
        "red": surface("red", (0.9, 0.05, 0.02), 0.4, glow=3.0), "white": surface("white", (0.9, 0.9, 0.85), 0.4, glow=2.0),
        "shell": surface("shell", (0.4, 0.41, 0.42), 0.34, metal=0.25, coat=0.3),
        "void": surface("void", (0.0012, 0.0012, 0.0013), 1.0), "floor": surface("floor", (0.03, 0.031, 0.033), 0.55, noise=0.1),
    }
    next(n for n in M["floor"].node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Specular IOR Level"].default_value = 0.12
    sc = bpy.context.scene
    sc.render.fps, sc.frame_start, sc.frame_end = FPS, 1, LAST
    room, letters = build_room(M), build_letters(M)
    bpy.context.view_layer.update()
    tree = tree_of([room, letters])
    build_slices(tree, max(abs(v.co.x) for v in letters.data.vertices) + 0.02, rng)
    build_rings(tree, rng)
    spot, head, legs = build_spot(M)
    drone, props = build_drone(M)
    for ob in drone.children:
        show(ob, PASS - 0.75)

    # The sheet of light leaving the drone's scanner, fading outward
    sheet_mat = bpy.data.materials.new("sheet")
    sheet_mat.use_nodes = True
    nt = sheet_mat.node_tree
    nt.nodes.clear()
    out, see, em, add = (nt.nodes.new(f"ShaderNode{k}") for k in ("OutputMaterial", "BsdfTransparent", "Emission", "AddShader"))
    where, far, fall, power = (nt.nodes.new(f"ShaderNode{k}") for k in ("TexCoord", "VectorMath", "MapRange", "Math"))
    far.operation, power.operation = "LENGTH", "MULTIPLY"
    fall.inputs["From Min"].default_value, fall.inputs["From Max"].default_value = 0.05, 1.9
    fall.inputs["To Min"].default_value, fall.inputs["To Max"].default_value = 1, 0
    em.inputs["Color"].default_value = (1.0, 0.95, 0.88, 1)
    nt.links.new(where.outputs["Object"], far.inputs[0])
    nt.links.new(far.outputs["Value"], fall.inputs["Value"])
    nt.links.new(fall.outputs[0], power.inputs[0])
    nt.links.new(power.outputs[0], em.inputs["Strength"])
    nt.links.new(see.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Surface"])
    p = Part("sheet")
    p.bm.faces.new([p.bm.verts.new((1.9 * math.cos(a), 1.9 * math.sin(a), 0)) for a in (2 * math.pi * k / 72 for k in range(72))]).material_index = p.slot("sheet")
    sheet = finish(p, {"sheet": sheet_mat})
    sheet.visible_shadow = sheet.visible_diffuse = False

    def lamp(name, energy, w, h, color=(1, 1, 1)):
        d = bpy.data.lights.new(name, "AREA")
        d.energy, d.shape, d.size, d.size_y, d.color = energy, "RECTANGLE", w, h, color
        ob = bpy.data.objects.new(name, d)
        ob.visible_camera = False
        sc.collection.objects.link(ob)
        return ob
    # Each robot carries its own small studio: a soft key, and a cool light from behind to draw its outline
    warm, cool = (1, 0.95, 0.88), (0.82, 0.9, 1)
    studio = [(lamp("spot_key", 62, 1.5, 0.9, warm), "spot", (1.7, 1.3, 1.7)), (lamp("spot_side", 34, 0.5, 1.6, warm), "spot", (2.3, -0.7, 0.7)),
              (lamp("spot_rim", 80, 1.8, 0.5, cool), "spot", (-1.7, -1.5, 1.5)), (lamp("spot_front", 15, 0.5, 1.4), "spot", (-1.7, 2.0, 1.1)),
              (lamp("drone_key", 16, 0.9, 0.6, warm), "drone", (0.9, -0.9, 0.9)), (lamp("drone_rim", 22, 1.0, 0.4, cool), "drone", (-0.8, 1.0, 0.8))]
    robots = bpy.data.collections.new("robots")
    for ob in [*spot.children_recursive, *drone.children_recursive]:
        if ob.type == "MESH":
            robots.objects.link(ob)
    for ob, _, _ in studio:
        if ob.name != "spot_key":
            ob.light_linking.receiver_collection = robots
    sc.world = sc.world or bpy.data.worlds.new("World")
    sc.world.use_nodes = True
    bg = next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value, bg.inputs[1].default_value = (0.0, 0.0, 0.0, 1), 0

    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.data.clip_start = 0.03
    cam.data.dof.use_dof = True
    sc.collection.objects.link(cam)
    sc.camera = cam

    for f in range(0, LAST + 2):
        t = (f - 1) / FPS

        def key(ob):
            ob.rotation_mode = "QUATERNION"
            ob.keyframe_insert("location", frame=f)
            ob.keyframe_insert("rotation_quaternion", frame=f)
        pose_spot(spot, head, legs, t, key)
        pose_drone(drone, props, t, key)
        eye, look, lens, focus, stop = camera_at(t)
        cam.matrix_world = Matrix.Translation(eye) @ (look - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4()
        key(cam)
        cam.data.lens, cam.data.dof.focus_distance, cam.data.dof.aperture_fstop = lens, focus, stop
        cam.data.keyframe_insert("lens", frame=f)
        cam.data.dof.keyframe_insert("focus_distance", frame=f)
        cam.data.dof.keyframe_insert("aperture_fstop", frame=f)
        place, heading = spot_place(t)
        fly = curve(DRONE, t)
        for ob, who, off in studio:
            aim = place + Vector((0, 0, 0.55)) if who == "spot" else fly
            spin = Matrix.Rotation(heading, 3, "Z") if who == "spot" else Matrix.Identity(3)
            off = Vector(off) * (0.74 if who == "spot" and t >= SWAP else 1)   # brighter for the wide view
            here = place + spin @ Vector(off) if who == "spot" else fly + Vector(off)
            ob.matrix_world = Matrix.Translation(here) @ (aim - here).to_track_quat("-Z", "Y").to_matrix().to_4x4()
            key(ob)
        sheet.matrix_world = Matrix.Translation(fly + Vector((0, 0.02, -0.1)))
        key(sheet)
        power.inputs[1].default_value = 0.02 * smooth((t - SCAN[0] + 0.25) / 0.3) * (1 - smooth((t - 9.4) / 0.9))
        power.inputs[1].keyframe_insert("default_value", frame=f)

    r, c = sc.render, sc.cycles
    r.engine = "CYCLES"
    c.samples, c.use_adaptive_sampling, c.use_denoising = SAMPLES, True, True
    c.max_bounces, c.diffuse_bounces, c.transparent_max_bounces, c.sample_clamp_indirect = 5, 2, 24, 3
    r.use_motion_blur, r.motion_blur_shutter = True, 0.4
    r.use_persistent_data = True
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA", "METAL", "HIP"):
        try:
            prefs.compute_device_type = kind
            prefs.refresh_devices()
            if any(d.type == kind for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == kind
                c.device = "GPU"
                break
        except TypeError:
            continue
    r.resolution_x, r.resolution_y = int(1920 * SCALE), int(1080 * SCALE)
    sc.view_settings.view_transform, sc.view_settings.look = "AgX", "AgX - Medium High Contrast"
    r.image_settings.file_format, r.image_settings.quality = "JPEG", 96
    os.makedirs(OUT, exist_ok=True)
    if SAVE:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "c4is.blend"), compress=True)
        return
    for f in range(START, STOP + 1):
        path = os.path.join(OUT, f"{f:04d}.jpg")
        if os.path.exists(path):
            continue
        sc.frame_set(f)
        r.filepath = path
        bpy.ops.render.render(write_still=True)


main()
