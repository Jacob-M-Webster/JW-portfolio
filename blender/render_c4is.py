"""The C4IS scene: Spot walks and scans, a drone takes over, and its scans build up into the letters C4IS.
One continuous camera move, about 12 seconds.

    blender -b -P blender/render_c4is.py -- OUT_DIR rough|final [scale] [samples] [first] [last]

rough uses plain gray shapes, for judging the camera and timing. Frames already in OUT_DIR are skipped, so a
stopped render picks up where it left off. Add "blend" at the end to save OUT_DIR/c4is.blend instead.

Units are meters. Spot walks along +Y, toward the letters.
"""
import math
import os
import random
import sys

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "blender"))
from parts import Part, clear  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
OUT = os.path.abspath(args[0])
ROUGH = args[1] != "final"
SCALE = float(args[2]) if len(args) > 2 else 0.4
SAMPLES = int(args[3]) if len(args) > 3 else 12
FPS, LENGTH = 30, 12.6
LAST = int(FPS * LENGTH)
START = int(args[4]) if len(args) > 4 else 1
STOP = int(args[5]) if len(args) > 5 else LAST

# ---------- timing, in seconds ----------
ORBIT = (2.3, 4.9)          # camera swings from Spot's front, along its side, to behind it
PASS = 4.7                  # the drone comes past the lens
CLOSE = (7.0, 8.5)          # close on the first slice
SCAN = (7.35, 11.1)         # slices stack up, slowly and then fast
WIDE = 11.3                 # camera has settled on the full view

ROOM_X, ROOM_Y0, ROOM_Y1, ROOM_Z = 13.0, -22.0, 17.0, 7.2
LETTER_Y, LETTER_H, LETTER_D = 11.5, 5.0, 1.5
SPOT_X, SPOT_Y0, SPOT_V, SPOT_STOP = -3.5, -10.2, 1.15, 11.2
SLICE = 0.1                 # Caelus works at 10 cm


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
def surface(name, color, rough=0.6, metal=0.0, glow=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Emission Color"].default_value = (*color, 1)
    b.inputs["Emission Strength"].default_value = glow
    return m


def finish(p, mats, parent=None):
    import bmesh
    me = bpy.data.meshes.new(p.name)
    bmesh.ops.recalc_face_normals(p.bm, faces=p.bm.faces)
    for f in p.bm.faces:
        f.smooth = True
    for e in p.bm.edges:
        e.smooth = len(e.link_faces) == 2 and e.calc_face_angle(0) < math.radians(35)
    p.bm.to_mesh(me)
    p.bm.free()
    for m in p.mats:
        me.materials.append(mats[m])
    ob = bpy.data.objects.new(p.name, me)
    bpy.context.scene.collection.objects.link(ob)
    if parent:
        ob.parent = parent
    return ob


def empty(name):
    ob = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(ob)
    return ob


# ---------- the robots ----------
HIP_Y, HIP_X, HIP_Z, THIGH, SHIN = 0.3, 0.17, 0.52, 0.32, 0.34


def build_spot(M):
    """A four-legged robot in Spot's proportions. Forward is +Y."""
    root = empty("spot")
    p = Part("spot_body")
    p.box(-0.12, 0.12, -0.42, 0.42, HIP_Z - 0.07, HIP_Z + 0.1, "spot", bevel=0.03, corner=0.05)
    p.box(-0.1, 0.1, 0.4, 0.5, HIP_Z - 0.05, HIP_Z + 0.075, "dark", bevel=0.02, corner=0.03)
    p.box(-0.1, 0.1, -0.48, -0.4, HIP_Z - 0.05, HIP_Z + 0.075, "dark", bevel=0.02, corner=0.03)
    for y in (-HIP_Y, HIP_Y):
        p.box(-HIP_X, HIP_X, y - 0.06, y + 0.06, HIP_Z - 0.055, HIP_Z + 0.055, "dark", bevel=0.02, corner=0.03)
    p.box(-0.08, 0.08, -0.3, 0.02, HIP_Z + 0.1, HIP_Z + 0.15, "dark", bevel=0.01, corner=0.02)
    p.disc(0, -0.2, 0.052, HIP_Z + 0.15, HIP_Z + 0.23, "metal", bevel=0.008)
    finish(p, M, root)
    legs = []
    for sy in (1, -1):
        for sx in (1, -1):
            thigh, shin = Part("thigh"), Part("shin")
            thigh.box(-0.032, 0.032, -0.05, 0.05, -THIGH - 0.03, 0.05, "spot", bevel=0.012, corner=0.02)
            shin.box(-0.018, 0.018, -0.022, 0.022, -SHIN, 0.02, "dark", bevel=0.006, corner=0.008)
            shin.box(-0.024, 0.024, -0.028, 0.028, -SHIN - 0.02, -SHIN + 0.03, "dark", bevel=0.01, corner=0.012)
            legs.append((sx, sy, finish(thigh, M, root), finish(shin, M, root)))
    return root, legs


def spot_y(t):
    """Walks, then eases to a stop."""
    ease = 1.0
    if t < SPOT_STOP - ease: return SPOT_Y0 + SPOT_V * t
    u = clamp((t - SPOT_STOP + ease) / ease)
    return SPOT_Y0 + SPOT_V * (SPOT_STOP - ease) + SPOT_V * ease * (u - u * u / 2)


def pose_spot(root, legs, t, key):
    period, lift = 0.56, 0.1
    y = spot_y(t)
    speed = (spot_y(t + 0.01) - spot_y(t - 0.01)) / 0.02 / SPOT_V
    bob = 0.008 * math.sin(4 * math.pi * t / period) * speed
    root.matrix_world = Matrix.Translation((SPOT_X, y, bob)) @ Matrix.Rotation(0.012 * speed * math.sin(2 * math.pi * t / period), 4, "Y")
    key(root)
    for sx, sy, thigh, shin in legs:
        # Diagonal pairs step together. A planted foot stays exactly where it landed.
        phase = t / period + (0.5 if sx * sy < 0 else 0)
        n, u = math.floor(phase), phase % 1
        start = (n - (0.5 if sx * sy < 0 else 0)) * period
        plant = lambda s: spot_y(s + period / 4) + sy * HIP_Y - 0.02
        if u < 0.5:
            fy, fz = plant(start), 0.02
        else:
            w = (u - 0.5) * 2
            fy, fz = mix(plant(start), plant(start + period), smooth(w)), 0.02 + lift * math.sin(math.pi * w) * min(1, speed * 1.5)
        dy, dz = fy - (y + sy * HIP_Y), fz - (HIP_Z + bob)
        d = min(math.hypot(dy, dz), THIGH + SHIN - 0.002)
        aim = math.atan2(dy, -dz)
        knee = math.acos((THIGH**2 + d * d - SHIN**2) / (2 * THIGH * d))
        a = aim - knee   # knees point backward, as on the real robot
        ky, kz = THIGH * math.sin(a), -THIGH * math.cos(a)
        b = math.atan2(dy * d / math.hypot(dy, dz) - ky, -(dz * d / math.hypot(dy, dz) - kz))
        x = sx * (HIP_X + 0.02)
        thigh.matrix_local = Matrix.Translation((x, sy * HIP_Y, HIP_Z)) @ Matrix.Rotation(a, 4, "X")
        shin.matrix_local = Matrix.Translation((x, sy * HIP_Y + ky, HIP_Z + kz)) @ Matrix.Rotation(b, 4, "X")
        key(thigh)
        key(shin)


def build_drone(M):
    """A faceted body on four carbon arms, like the Caelus render. Forward is +Y."""
    root = empty("drone")
    p = Part("drone_body")
    low = [(0.13 * math.cos(a), 0.2 * math.sin(a), -0.02) for a in (math.pi / 4 * i + math.pi / 8 for i in range(8))]
    mid = [(x * 1.12, y * 1.12, 0.03) for x, y, _ in low]
    top = [(x * 0.5, y * 0.55 - 0.02, 0.085) for x, y, _ in low]
    bottom = [(x * 0.7, y * 0.7, -0.06) for x, y, _ in low]
    rings = [[p.bm.verts.new(v) for v in ring] for ring in (bottom, low, mid, top)]
    s = p.slot("drone")
    for a, b in zip(rings, rings[1:]):
        for i in range(8):
            p.bm.faces.new((a[i], a[(i + 1) % 8], b[(i + 1) % 8], b[i])).material_index = s
    p.bm.faces.new(rings[-1]).material_index = s
    p.bm.faces.new(rings[0][::-1]).material_index = s
    p.disc(0, 0.02, 0.045, -0.125, -0.06, "metal", bevel=0.008)
    props = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            hx, hy = sx * 0.33, sy * 0.33
            p.tube([(sx * 0.07, sy * 0.09, 0.005), (hx, hy, 0.005)], 0.013, "dark", n=10)
            p.disc(hx, hy, 0.024, -0.02, 0.045, "dark", bevel=0.004, n=20)
            p.tube([(hx * 0.6, hy * 0.6, 0.0), (hx * 0.72, hy * 0.72, -0.17)], 0.006, "dark", n=8)
            blade = Part("prop")
            for k in range(3):
                a = 2 * math.pi * k / 3
                c, d = math.cos(a), math.sin(a)
                pts = [(0.012, -0.01), (0.07, -0.02), (0.16, -0.013), (0.175, 0), (0.15, 0.011), (0.06, 0.014), (0.012, 0.01)]
                blade.prism([(c * u - d * v, d * u + c * v) for u, v in pts], 0.05, 0.054, "dark")
            ob = finish(blade, M, root)
            props.append((ob, hx, hy, sx * sy))
    finish(p, M, root)
    return root, props


# The drone: past the lens, on to the inside of the C, then up and away to the top right
DRONE = [(PASS - 1.0, (-1.9, -10.4, 2.3)), (PASS + 0.05, (-2.95, -5.7, 1.5)), (6.0, (-4.3, 1.8, 1.25)), (7.0, (-5.6, 7.1, 0.75)),
         (8.3, (-5.45, 7.7, 0.62)), (9.4, (-2.6, 5.6, 2.2)), (10.6, (2.2, -0.6, 4.7)), (11.6, (2.95, -3.2, 5.25)), (13.0, (3.0, -3.2, 5.3))]


def pose_drone(root, props, t, key):
    p = curve(DRONE, t)
    v = (curve(DRONE, t + 0.05) - curve(DRONE, t - 0.05)) / 0.1
    a = (curve(DRONE, t + 0.12) - 2 * p + curve(DRONE, t - 0.12)) / 0.0144
    p.z += 0.02 * math.sin(t * 3.1)
    p.x += 0.015 * math.sin(t * 2.3)
    root.matrix_world = (Matrix.Translation(p) @ Matrix.Rotation(max(-0.4, min(0.4, (v.x * 0.05 + a.x * 0.05))), 4, "Y")
                         @ Matrix.Rotation(max(-0.4, min(0.4, -(v.y * 0.05 + a.y * 0.05))), 4, "X"))
    key(root)
    for ob, x, y, way in props:
        ob.matrix_local = Matrix.Translation((x, y, 0)) @ Matrix.Rotation(way * t * 2 * math.pi * 23.7, 4, "Z")
        key(ob)


# ---------- the room and what the scans see ----------
def build_letters(M):
    cu = bpy.data.curves.new("letters", "FONT")
    cu.body, cu.align_x, cu.extrude = "C4IS", "CENTER", LETTER_D / 2
    for name in ("C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(name):
            cu.font = bpy.data.fonts.load(name)
            break
    cu.space_character = 1.08
    tmp = bpy.data.objects.new("tmp", cu)
    bpy.context.scene.collection.objects.link(tmp)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp)
    zs = [v.co.y for v in me.vertices]
    k = LETTER_H / (max(zs) - min(zs))
    me.transform(Matrix.Translation((0, LETTER_Y, 0)) @ Matrix.Rotation(math.pi / 2, 4, "X") @ Matrix.Scale(k, 4, (1, 0, 0))
                 @ Matrix.Scale(k, 4, (0, 1, 0)) @ Matrix.Translation((0, -min(zs), 0)))
    me.materials.clear()
    me.materials.append(M["wall"])
    ob = bpy.data.objects.new("letters", me)
    bpy.context.scene.collection.objects.link(ob)
    xs = [v.co.x for v in me.vertices]
    print("letters", round(min(xs), 2), "to", round(max(xs), 2))
    return ob


def build_room(M):
    p = Part("room")
    p.box(-ROOM_X, ROOM_X, ROOM_Y0, ROOM_Y1, -0.2, 0, "floor")
    p.box(-ROOM_X - 0.2, -ROOM_X, ROOM_Y0, ROOM_Y1, 0, ROOM_Z, "wall")
    p.box(ROOM_X, ROOM_X + 0.2, ROOM_Y0, ROOM_Y1, 0, ROOM_Z, "wall")
    p.box(-ROOM_X, ROOM_X, ROOM_Y1, ROOM_Y1 + 0.2, 0, ROOM_Z, "wall")
    # Something for the scans to find besides flat walls
    for x in (-8.6, 0, 8.6):
        p.box(x - 0.3, x + 0.3, ROOM_Y1 - 0.6, ROOM_Y1, 0, ROOM_Z, "wall")
    for s in (-1, 1):
        for y in (0, 6.5, 13):
            p.box(s * ROOM_X - (0.5 if s > 0 else 0), s * ROOM_X + (0.5 if s < 0 else 0), y - 0.3, y + 0.3, 0, ROOM_Z, "wall")
    for x, y, w, h in ((-10.6, 4.5, 1.2, 1.1), (-9.7, 5.6, 0.8, 0.7), (10.4, 9.0, 1.4, 1.5), (10.9, 7.2, 0.9, 0.9)):
        p.box(x - w / 2, x + w / 2, y - w / 2, y + w / 2, 0, h, "wall")
    return finish(p, M)


def tree_of(obs):
    verts, faces = [], []
    for ob in obs:
        n = len(verts)
        verts += [ob.matrix_world @ v.co for v in ob.data.vertices]
        faces += [[n + i for i in f.vertices] for f in ob.data.polygons]
    return BVHTree.FromPolygons(verts, faces)


def dots(name, points, size, mat):
    """Many tiny diamonds in one mesh."""
    verts, faces = [], []
    for p in points:
        n = len(verts)
        verts += [(p.x + size, p.y, p.z), (p.x - size, p.y, p.z), (p.x, p.y + size, p.z), (p.x, p.y - size, p.z),
                  (p.x, p.y, p.z + size), (p.x, p.y, p.z - size)]
        for a, b in ((0, 2), (2, 1), (1, 3), (3, 0)):
            faces += [(n + a, n + b, n + 4), (n + b, n + a, n + 5)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    ob.visible_shadow = False
    bpy.context.scene.collection.objects.link(ob)
    return ob


def slice_time(k, count):
    """The first slices come one by one, the rest faster and faster."""
    u = k / (count - 1)
    return mix(SCAN[0], SCAN[1], u ** 0.42)


def build_slices(tree, rng):
    count = int((ROOM_Z - 0.3) / SLICE)
    out = []
    for k in range(count):
        z, pts = 0.12 + k * SLICE, []
        for ox, oy in ((-5.6, 7.6), (0.0, 5.2), (5.6, 6.6)):
            for i in range(1500):
                a = 2 * math.pi * (i + rng.random()) / 1500
                hit, _, _, dist = tree.ray_cast(Vector((ox, oy, z)), Vector((math.cos(a), math.sin(a), 0)), 40)
                if hit is not None and rng.random() < 0.94:
                    pts.append(hit + Vector((rng.gauss(0, 0.012), rng.gauss(0, 0.012), rng.gauss(0, 0.006))))
        m = surface(f"slice_{k}", (0.80, 0.82, 0.84), 1, 0, 0)
        out.append((slice_time(k, count), dots(f"slice_{k}", pts, 0.0125, m), m, z))
    return out


def key_slices(slices):
    for at, ob, m, _ in slices:
        f = at * FPS + 1
        for frame, hidden in ((0, True), (f, False)):
            ob.hide_render = ob.hide_viewport = hidden
            ob.keyframe_insert("hide_render", frame=frame)
            ob.keyframe_insert("hide_viewport", frame=frame)
        glow = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Emission Strength"]
        for frame, value in ((f, 5.0), (f + 14, 0.75)):
            glow.default_value = value
            glow.keyframe_insert("default_value", frame=frame)


def build_rings(tree, rng, M):
    """What Spot's own scanner sees: rings on the floor around it, left behind as it walks."""
    out = []
    for step in range(int(6.4 / 0.32)):
        t = 0.25 + step * 0.32
        eye, pts = Vector((SPOT_X, spot_y(t) - 0.2, 0.71)), []
        for ring in range(9):
            down = math.radians(8.5 + ring * 4.2)
            for i in range(420):
                a = 2 * math.pi * (i + rng.random()) / 420
                d = Vector((math.cos(a) * math.cos(down), math.sin(a) * math.cos(down), -math.sin(down)))
                hit, _, _, dist = tree.ray_cast(eye, d, 5.5)
                if hit is not None and dist > 0.9 and rng.random() < 0.8:
                    pts.append(hit)
        m = surface(f"ring_{step}", (0.80, 0.82, 0.84), 1, 0, 0)
        ob = dots(f"ring_{step}", pts, 0.007, m)
        f = t * FPS + 1
        for frame, hidden in ((0, True), (f, False), (f + 42, True)):
            ob.hide_render = hidden
            ob.keyframe_insert("hide_render", frame=frame)
        glow = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Emission Strength"]
        for frame, value in ((f, 1.6), (f + 42, 0.0)):
            glow.default_value = value
            glow.keyframe_insert("default_value", frame=frame)
        out.append(ob)
    eye = Vector((SPOT_X, spot_y(99) - 0.2, 0.71))
    for ring in range(15):
        down, pts = math.radians(2.1 + 1.25 * ring + 0.13 * ring * ring), []
        for i in range(2600):
            a = 2 * math.pi * (i + rng.random()) / 2600
            d = Vector((math.cos(a) * math.cos(down), math.sin(a) * math.cos(down), -math.sin(down)))
            hit, _, _, dist = tree.ray_cast(eye, d, 30)
            if hit is not None and hit.z < 0.03 and rng.random() < 0.85:
                pts.append(hit)
        m = surface(f"floor_{ring}", (0.80, 0.82, 0.84), 1, 0, 0.55)
        ob = dots(f"floor_{ring}", pts, 0.011, m)
        for frame, hidden in ((0, True), ((10.2 + ring * 0.07) * FPS, False)):
            ob.hide_render = hidden
            ob.keyframe_insert("hide_render", frame=frame)
    return out


# ---------- the camera ----------
def camera_at(t):
    """Where the camera is, and what it looks at. One take from start to finish."""
    body = Vector((SPOT_X, spot_y(t), 0.5))
    # Around Spot: ahead of it, along its right side, then behind
    u = smooth((t - ORBIT[0]) / (ORBIT[1] - ORBIT[0]))
    angle = mix(math.radians(82), math.radians(-88), u)
    radius = mix(mix(3.3, 2.3, smooth(t / 2.6)), 2.7, u)
    around = body + Vector((math.cos(angle) * radius, math.sin(angle) * radius, mix(-0.12, 0.85, u)))
    look_spot = body + Vector((0, mix(0, 0.9, u), mix(0.02, 0.18, u)))

    drone = curve(DRONE, t)
    # Latch on to the drone as it goes by, and fall in behind it
    chase = curve([(PASS, (0.55, -2.4, 0.35)), (6.1, (0.35, -1.55, 0.3)), (7.0, (0.62, -0.75, 0.24)), (CLOSE[0] + 0.6, (0.5, -0.42, 0.16)),
                   (CLOSE[1], (0.62, -0.5, 0.2))], t) + drone
    ahead = curve([(PASS, (0, 1.2, 0)), (6.4, (0, 1.0, -0.02)), (CLOSE[0] + 0.4, (-0.35, 1.4, 0.0)), (CLOSE[1], (-0.3, 1.8, 0.08))], t) + drone
    v = smooth((t - PASS + 0.15) / 1.15)
    eye, look = around.lerp(chase, v), look_spot.lerp(ahead, v)

    # Pull all the way back
    w = smooth((t - CLOSE[1] + 0.1) / (WIDE - CLOSE[1]))
    drift = 0.25 * max(0, t - WIDE)
    eye = eye.lerp(Vector((0.4, -9.3 - drift, 4.3)), w)
    look = look.lerp(Vector((0.0, 9.0, 2.75)), smooth((t - CLOSE[1] + 0.1) / (WIDE - CLOSE[1]) * 1.15))
    lens = mix(28, mix(37, 27, w), smooth((t - 6.4) / 1.1))
    return eye, look, lens


# ---------- put it together ----------
def main():
    clear()
    rng = random.Random(4)
    if ROUGH:
        M = {"spot": surface("spot", (0.5, 0.42, 0.16)), "dark": surface("dark", (0.07, 0.07, 0.075)), "metal": surface("metal", (0.4, 0.4, 0.4)),
             "drone": surface("drone", (0.34, 0.35, 0.36), 0.5), "wall": surface("wall", (0.002, 0.002, 0.002), 1.0),
             "floor": surface("floor", (0.055, 0.057, 0.06), 0.55)}
    else:
        raise SystemExit("The final look comes after the camera and timing are agreed.")
    sc = bpy.context.scene
    sc.render.fps, sc.frame_start, sc.frame_end = FPS, 1, LAST
    room, letters = build_room(M), build_letters(M)
    bpy.context.view_layer.update()
    tree = tree_of([room, letters])
    slices = build_slices(tree, rng)
    key_slices(slices)
    build_rings(tree, rng, M)
    spot, legs = build_spot(M)
    drone, props = build_drone(M)

    for ob in drone.children:
        for frame, hidden in ((0, True), ((PASS - 0.75) * FPS, False)):
            ob.hide_render = hidden
            ob.keyframe_insert("hide_render", frame=frame)

    # The sheet of light leaving the drone's scanner
    p = Part("sheet")
    p.disc(0, 0, 2.6, 0, 0.0015, "sheet", n=64)
    M["sheet"] = bpy.data.materials.new("sheet")
    M["sheet"].use_nodes = True
    nt = M["sheet"].node_tree
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    clear_, em, blend = nt.nodes.new("ShaderNodeBsdfTransparent"), nt.nodes.new("ShaderNodeEmission"), nt.nodes.new("ShaderNodeAddShader")
    em.inputs["Color"].default_value = (1.0, 0.93, 0.84, 1)
    nt.links.new(clear_.outputs[0], blend.inputs[0])
    nt.links.new(em.outputs[0], blend.inputs[1])
    nt.links.new(blend.outputs[0], out.inputs["Surface"])
    sheet = finish(p, M)
    sheet.visible_shadow = False

    # Lights: a soft one that stays with Spot, one with the drone, and a faint fill
    def lamp(name, kind, energy, size=1.0):
        d = bpy.data.lights.new(name, kind)
        d.energy = energy
        if kind == "AREA":
            d.size = size
        ob = bpy.data.objects.new(name, d)
        sc.collection.objects.link(ob)
        return ob
    over_spot, over_drone = lamp("over_spot", "AREA", 95, 1.6), lamp("over_drone", "AREA", 40, 0.9)
    rim = lamp("rim", "AREA", 60, 1.2)
    sc.world = sc.world or bpy.data.worlds.new("World")
    sc.world.use_nodes = True
    bg = next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value, bg.inputs[1].default_value = (0.55, 0.65, 0.8, 1), 0.006

    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.data.clip_start = 0.03
    sc.collection.objects.link(cam)
    sc.camera = cam

    for f in range(1, LAST + 1):
        t = (f - 1) / FPS

        def key(ob):
            ob.rotation_mode = "QUATERNION"
            ob.keyframe_insert("location", frame=f)
            ob.keyframe_insert("rotation_quaternion", frame=f)
        pose_spot(spot, legs, t, key)
        pose_drone(drone, props, t, key)
        eye, look, lens = camera_at(t)
        cam.matrix_world = Matrix.Translation(eye) @ (look - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4()
        cam.data.lens = lens
        cam.data.keyframe_insert("lens", frame=f)
        key(cam)
        here, there = Vector((SPOT_X, spot_y(t), 0.5)), curve(DRONE, t)
        for ob, at, aim in ((over_spot, here + Vector((1.4, 0.8, 2.6)), here), (rim, here + Vector((-1.6, -1.8, 1.5)), here),
                            (over_drone, there + Vector((0.8, -0.7, 1.3)), there)):
            ob.matrix_world = Matrix.Translation(at) @ (aim - at).to_track_quat("-Z", "Y").to_matrix().to_4x4()
            key(ob)
        sheet.matrix_world = Matrix.Translation(there - Vector((0, -0.02, 0.095)))
        key(sheet)
        em.inputs["Strength"].default_value = 0.007 * smooth((t - SCAN[0] + 0.25) / 0.3) * (1 - smooth((t - 9.2) / 0.9))
        em.inputs["Strength"].keyframe_insert("default_value", frame=f)

    sc.render.engine = "CYCLES"
    sc.cycles.samples, sc.cycles.use_denoising = SAMPLES, True
    sc.cycles.max_bounces, sc.cycles.transparent_max_bounces = 3, 12
    sc.render.use_persistent_data = True
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA", "METAL", "HIP"):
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
    sc.render.resolution_x, sc.render.resolution_y = int(1920 * SCALE), int(1080 * SCALE)
    sc.view_settings.view_transform = "AgX"
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 93
    os.makedirs(OUT, exist_ok=True)
    if args[-1] == "blend":
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "c4is.blend"), compress=True)
        return
    for f in range(START, STOP + 1):
        path = os.path.join(OUT, f"{f:04d}.jpg")
        if os.path.exists(path):
            continue
        sc.frame_set(f)
        sc.render.filepath = path
        bpy.ops.render.render(write_still=True)


main()
