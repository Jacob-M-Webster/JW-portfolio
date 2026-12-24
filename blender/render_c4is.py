"""The C4IS scene: Spot walks and scans, a drone takes over, and its scans build up into the letters C4IS.
One continuous camera move, about 13 seconds.

    blender -b -P blender/render_c4is.py -- OUT_DIR [scale] [samples] [first] [last]

Scale 1 is 1920 x 1080. Frames already in OUT_DIR are skipped, so a stopped render picks up where it left off.
Use "blend" in place of the scale to save OUT_DIR/c4is.blend instead, or "look" for four close-ups of the robots.

Units are meters. Spot walks along +Y, toward the letters. It is modeled on the lab's own Spot: garnet shell,
carbon legs, folded arm with a claw, a thermal camera under it, and a scanner on the back. No logos.
"""
import math
import os
import random
import sys

import bpy  # first: it makes the modules below importable
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "blender"))
from parts import Part, clear  # noqa: E402
from robots import (HEAD, HIP_Y, HIP_Z, LEG_X, SHIN, THIGH, at, build_drone, build_spot, finish,  # noqa: E402
                    materials, simple)

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
OUT = os.path.abspath(args[0])
SAVE, LOOK = (len(args) > 1 and args[1] == w for w in ("blend", "look"))
SCALE = float(args[1]) if len(args) > 1 and not (SAVE or LOOK) else 1.0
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


# ---------- the robots ----------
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
    head.matrix_local = at(*HEAD) @ Matrix.Rotation(nod, 4, "X")
    key(head)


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
        ob.matrix_local = at(x, y, 0) @ Matrix.Rotation(way * t * FPS * 2 * math.pi * 0.43, 4, "Z")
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
    M = materials()
    M["void"], M["floor"] = simple("void", (0.0012, 0.0012, 0.0013), 1.0), simple("floor", (0.02, 0.0205, 0.022), 0.6)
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
    studio = [(lamp("spot_key", 88, 1.5, 1.1, warm), "spot", (1.9, 1.2, 2.0)), (lamp("spot_side", 20, 0.9, 1.8, warm), "spot", (2.5, -0.8, 0.8)),
              (lamp("spot_rim", 60, 2.2, 0.9, cool), "spot", (-1.8, -1.5, 1.7)), (lamp("spot_front", 11, 1.0, 1.4), "spot", (-1.8, 2.1, 1.2)),
              (lamp("drone_key", 22, 0.9, 0.7, warm), "drone", (0.9, -0.7, 1.2)), (lamp("drone_rim", 17, 1.4, 0.7, cool), "drone", (-0.9, 1.0, 0.9)),
              (lamp("drone_low", 5, 1.2, 0.8), "drone", (0.6, -1.2, -0.3))]
    robots = bpy.data.collections.new("robots")
    for ob in [*spot.children_recursive, *drone.children_recursive]:
        if ob.type == "MESH":
            robots.objects.link(ob)
    for ob, _, _ in studio:
        if ob.name != "spot_key":
            ob.light_linking.receiver_collection = robots
    sc.world = sc.world or bpy.data.worlds.new("World")
    sc.world.use_nodes = True
    # What the robots reflect: a dim lab ceiling with rows of lamps. The camera itself sees black.
    nt = sc.world.node_tree
    bg = next(n for n in nt.nodes if n.type == "BACKGROUND")

    def calc(op, a, b=0.0):
        n = nt.nodes.new("ShaderNodeMath")
        n.operation = op
        for v, socket in ((a, n.inputs[0]), (b, n.inputs[1])):
            if isinstance(v, bpy.types.NodeSocket):
                nt.links.new(v, socket)
            else:
                socket.default_value = v
        return n.outputs[0]
    split = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(nt.nodes.new("ShaderNodeTexCoord").outputs["Generated"], split.inputs[0])
    x, y, z = split.outputs
    height = calc("MAXIMUM", z, 0.08)
    across, along = calc("DIVIDE", x, height), calc("DIVIDE", y, height)
    rows = calc("GREATER_THAN", calc("SINE", calc("MULTIPLY", across, 3.4)), 0.86)
    gaps = calc("GREATER_THAN", calc("SINE", calc("MULTIPLY", along, 2.6)), -0.5)
    lamps = calc("MULTIPLY", calc("MULTIPLY", rows, gaps), calc("GREATER_THAN", z, 0.16))
    level = calc("ADD", calc("ADD", 0.02, calc("MULTIPLY", calc("MAXIMUM", z, 0.0), 0.05)), calc("MULTIPLY", lamps, 1.5))
    unseen = calc("SUBTRACT", 1.0, nt.nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"])
    nt.links.new(calc("MULTIPLY", level, unseen), bg.inputs[1])
    bg.inputs[0].default_value = (0.95, 0.97, 1.0, 1)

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
        # Spot changes places during the close-up, so its light has to come up slowly, not snap on
        glow = studio[0][0].data
        glow.energy = 88 * (1 if t < SWAP - 0.5 / FPS else smooth((t - 9.4) / 1.6))
        glow.keyframe_insert("energy", frame=f)
        sheet.matrix_world = Matrix.Translation(fly + Vector((0, 0.02, -0.1)))
        key(sheet)
        power.inputs[1].default_value = 0.02 * smooth((t - SCAN[0] + 0.25) / 0.3) * (1 - smooth((t - 9.4) / 0.9))
        power.inputs[1].keyframe_insert("default_value", frame=f)

    r, c = sc.render, sc.cycles
    r.engine = "CYCLES"
    c.samples, c.use_adaptive_sampling, c.use_denoising = SAMPLES, True, True
    c.max_bounces, c.diffuse_bounces, c.transparent_max_bounces, c.sample_clamp_indirect = 6, 3, 24, 3
    r.use_motion_blur, r.motion_blur_shutter = True, 0.45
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
    sc.view_settings.exposure = 0.45
    r.image_settings.file_format, r.image_settings.quality = "JPEG", 96
    os.makedirs(OUT, exist_ok=True)
    if SAVE:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "c4is.blend"), compress=True)
        return
    if LOOK:
        r.resolution_percentage, r.use_motion_blur = 60, False
        cam.animation_data_clear()
        cam.data.animation_data_clear()
        for name, t, who, off, aim, lens in (("spot", 1.6, "spot", (1.5, 1.55, 0.35), (0, 0.02, 0.02), 42), ("face", 1.6, "spot", (0.55, 1.25, 0.25), (0, 0.38, 0.12), 58),
                                             ("side", 1.6, "spot", (1.5, -0.45, 0.6), (0, 0.0, 0.04), 52), ("drone", 5.8, "drone", (0.75, -0.95, 0.42), (0, 0, -0.01), 42)):
            sc.frame_set(int(t * FPS) + 1)
            here = spot_place(t)[0] + Vector((0, 0, 0.6)) if who == "spot" else curve(DRONE, t)
            eye, look = here + Vector(off), here + Vector(aim)
            cam.matrix_world = Matrix.Translation(eye) @ (look - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4()
            cam.data.lens, cam.data.dof.focus_distance, cam.data.dof.aperture_fstop = lens, (look - eye).length - 0.12, 8
            r.filepath = os.path.join(OUT, f"look_{name}.jpg")
            bpy.ops.render.render(write_still=True)
        return
    for f in range(START, STOP + 1):
        path = os.path.join(OUT, f"{f:04d}.jpg")
        if os.path.exists(path):
            continue
        sc.frame_set(f)
        r.filepath = path
        bpy.ops.render.render(write_still=True)


main()
