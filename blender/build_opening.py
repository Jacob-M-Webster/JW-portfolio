"""Builds the models for the opening scene.

Run in Blender:   Scripting tab > open this file > Run
Run headless:     blender -b -P blender/build_opening.py
                  (or with the bpy package: python blender/build_opening.py)

Writes src/scripts/scene/opening.glb and src/scripts/scene/pile.json. Add --blend to
also save an editable blender/opening.blend, or --no-pile to skip the slow pile physics.

One unit is one stud. Blender is Z-up, the site is Y-up: +Y here is "up the screen".
The site finds parts by object name and pivot, so keep those if you edit anything.
"""
import json
import math
import os
import random
import sys

import bpy  # first: it makes the modules below importable
import bmesh
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

try:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
except NameError:
    ROOT = bpy.path.abspath("//..")
if not os.path.isdir(os.path.join(ROOT, "blender")) and bpy.context.space_data:
    text = getattr(bpy.context.space_data, "text", None)
    if text and text.filepath:
        ROOT = os.path.dirname(os.path.dirname(bpy.path.abspath(text.filepath)))

BRICK_H = 1.2
STUD_R, STUD_H = 0.3, 0.21
UPPER_L, FORE_L = 38.0, 30.0   # shoulder to elbow, elbow to wrist
TOOL_L = 11.0           # wrist to the tip of either gripper
BRICKS = {"brick_2x2": 2, "brick_2x4": 4, "brick_2x6": 6}
SPARES = {"brick_2x2": 14, "brick_2x4": 26, "brick_2x6": 14}   # never picked, so they lie underneath

COLORS = {
    "plastic": ((0.80, 0.08, 0.05), 0.32, 0.0),
    "shell": ((0.58, 0.60, 0.62), 0.36, 0.35),
    "dark": ((0.035, 0.038, 0.045), 0.5, 0.0),
    "metal": ((0.55, 0.57, 0.6), 0.28, 1.0),
    "accent": ((1.0, 0.33, 0.02), 0.4, 0.0),
}


def material(name):
    m = bpy.data.materials.get(name)
    if m:
        return m
    rgb, rough, metal = COLORS[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    return m


class Part:
    """Collects simple solids into one mesh object."""

    def __init__(self, name):
        self.name, self.bm, self.mats = name, bmesh.new(), []

    def slot(self, mat):
        if mat not in self.mats:
            self.mats.append(mat)
        return self.mats.index(mat)

    def prism(self, outline, z0, z1, mat, bevel=0.0, segments=2, bottom=True):
        """Extrude a counter-clockwise outline, rounding the top edge."""
        bm, n, idx = self.bm, len(outline), self.slot(mat)
        center = Vector((sum(p[0] for p in outline) / n, sum(p[1] for p in outline) / n))
        rings = [[bm.verts.new((x, y, z0)) for x, y in outline]]
        steps = [(0, z1 - bevel)] + [
            (bevel * (1 - math.cos(a)), z1 - bevel + bevel * math.sin(a))
            for a in (math.pi / 2 * i / segments for i in range(1, segments + 1))
        ] if bevel else [(0, z1)]
        normals = []
        for i in range(n):
            a, b, c = (Vector(outline[(i + k) % n]) for k in (-1, 0, 1))
            e1, e2 = (b - a).normalized(), (c - b).normalized()
            m = Vector((e1.y + e2.y, -e1.x - e2.x)).normalized()
            normals.append(m / max(0.4, m.dot(Vector((e1.y, -e1.x)))))
        for inset, z in steps:
            rings.append([bm.verts.new((p[0] - nn.x * inset, p[1] - nn.y * inset, z))
                          for p, nn in zip(outline, normals)])
        for lo, hi in zip(rings, rings[1:]):
            for i in range(n):
                j = (i + 1) % n
                bm.faces.new((lo[i], lo[j], hi[j], hi[i])).material_index = idx
        bm.faces.new(rings[-1]).material_index = idx
        if bottom:
            bm.faces.new(rings[0][::-1]).material_index = idx
        return center

    def disc(self, x, y, r, z0, z1, mat, bevel=0.0, n=28, bottom=True):
        self.prism([(x + r * math.cos(2 * math.pi * i / n), y + r * math.sin(2 * math.pi * i / n))
                    for i in range(n)], z0, z1, mat, bevel, bottom=bottom)

    def ring(self, x, y, r0, r1, z, mat, n=24):
        """A flat skirt around a stud, so baked shading has somewhere to fade out."""
        idx, at = self.slot(mat), lambda r, i: (x + r * math.cos(2 * math.pi * i / n),
                                                y + r * math.sin(2 * math.pi * i / n), z)
        inner = [self.bm.verts.new(at(r0, i)) for i in range(n)]
        outer = [self.bm.verts.new(at(r1, i)) for i in range(n)]
        for i in range(n):
            j = (i + 1) % n
            self.bm.faces.new((inner[i], outer[i], outer[j], inner[j])).material_index = idx

    def box(self, x0, x1, y0, y1, z0, z1, mat, bevel=0.0, corner=0.0):
        if corner:
            pts = []
            for cx, cy, a0 in ((x1 - corner, y0 + corner, -90), (x1 - corner, y1 - corner, 0),
                               (x0 + corner, y1 - corner, 90), (x0 + corner, y0 + corner, 180)):
                for k in range(5):
                    a = math.radians(a0 + 22.5 * k)
                    pts.append((cx + corner * math.cos(a), cy + corner * math.sin(a)))
        else:
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        self.prism(pts, z0, z1, mat, bevel)

    def hull(self, x0, r0, x1, r1, z0, z1, mat, bevel=0.0, n=18):
        """A tapered capsule: two circles and their shared tangents."""
        a = math.acos((r0 - r1) / (x1 - x0))
        pts = [(x1 + r1 * math.cos(t), r1 * math.sin(t)) for t in
               (-a + 2 * a * i / n for i in range(n + 1))]
        pts += [(x0 + r0 * math.cos(t), r0 * math.sin(t)) for t in
                (a + (2 * math.pi - 2 * a) * i / n for i in range(n + 1))]
        self.prism(pts, z0, z1, mat, bevel)

    def tube(self, path, r, mat, n=8):
        """A round cable through a list of points."""
        bm, idx, rings = self.bm, self.slot(mat), []
        pts = [Vector(p) for p in path]
        for i, p in enumerate(pts):
            d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
            side = d.cross(Vector((0, 0, 1))).normalized()
            up = side.cross(d)
            rings.append([bm.verts.new(p + r * (math.cos(2 * math.pi * k / n) * side
                                                + math.sin(2 * math.pi * k / n) * up))
                          for k in range(n)])
        for a, b in zip(rings, rings[1:]):
            for k in range(n):
                j = (k + 1) % n
                bm.faces.new((a[k], a[j], b[j], b[k])).material_index = idx

    def finish(self, ao=1.2, strength=0.75):
        bm = self.bm
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        for f in bm.faces:
            if len(f.verts) == 4 and abs(f.normal.z) > 0.999 and f.normal.z < 0 and any(
                    len(e.link_faces) == 1 for e in f.edges):
                f.normal_flip()
            f.smooth = True
        for e in bm.edges:
            e.smooth = len(e.link_faces) == 2 and e.calc_face_angle(0) < math.radians(50)
        # Soft contact shading, baked per vertex by casting rays over each hemisphere.
        tree, rng = BVHTree.FromBMesh(bm), random.Random(1)
        dirs = []
        while len(dirs) < 48:
            v = Vector([rng.uniform(-1, 1) for _ in range(3)])
            if 0.1 < v.length < 1:
                dirs.append(v.normalized())
        bm.normal_update()
        layer = bm.loops.layers.float_color.new("AO")
        for v in bm.verts:
            o, hit, total = v.co + v.normal * 0.02, 0.0, 0.0
            for d in dirs:
                w = d.dot(v.normal)
                if w <= 0.05:
                    continue
                total += w
                loc, _, _, dist = tree.ray_cast(o, d, ao)
                if loc is not None:
                    hit += w * (1 - dist / ao)
            shade = 1 - strength * hit / max(total, 1e-6)
            for loop in v.link_loops:
                loop[layer] = (shade, shade, shade, 1)
        me = bpy.data.meshes.new(self.name)
        bm.to_mesh(me)
        bm.free()
        for m in self.mats:
            me.materials.append(material(m))
        ob = bpy.data.objects.new(self.name, me)
        bpy.context.scene.collection.objects.link(ob)
        mod = ob.modifiers.new("Normals", "WEIGHTED_NORMAL")
        mod.keep_sharp = True
        return ob


def build_brick(name, length):
    """2 x length studs, centred, sitting on z = 0, hollow underneath like the real thing."""
    p, gap, wall = Part(name), 0.02, 0.19
    hx, hy = length / 2 - gap, 1 - gap
    p.box(-hx, hx, -hy, hy, 0, BRICK_H, "plastic", bevel=0.055, corner=0.055)
    bm = p.bm
    bm.faces.ensure_lookup_table()
    base = min(bm.faces, key=lambda f: f.calc_center_median().z)
    bmesh.ops.inset_region(bm, faces=[base], thickness=wall)
    for v in base.verts:
        v.co.x = math.copysign(min(abs(v.co.x), hx - wall), v.co.x)
        v.co.y = math.copysign(min(abs(v.co.y), hy - wall), v.co.y)
    roof = bmesh.ops.extrude_face_region(bm, geom=[base])
    bmesh.ops.translate(bm, vec=(0, 0, BRICK_H - 0.2),
                        verts=[g for g in roof["geom"] if isinstance(g, bmesh.types.BMVert)])
    if base.is_valid:
        bm.faces.remove(base)
    for i in range(length - 1):
        p.disc(i - length / 2 + 1, 0, 0.4, 0.02, BRICK_H - 0.2, "plastic", n=16)
    for i in range(length):
        for y in (-0.5, 0.5):
            p.disc(i - length / 2 + 0.5, y, STUD_R, BRICK_H, BRICK_H + STUD_H, "plastic",
                   bevel=0.045, n=24, bottom=False)
            p.ring(i - length / 2 + 0.5, y, STUD_R + 0.001, 0.44, BRICK_H + 0.004, "plastic")
    return p.finish(ao=0.5, strength=1.0)


def build_plate_stud():
    p = Part("plate_stud")
    p.disc(0, 0, STUD_R, 0, STUD_H, "plastic", bevel=0.05, n=16, bottom=False)
    p.ring(0, 0, STUD_R + 0.001, 0.48, 0.004, "plastic", n=16)
    return p.finish(ao=0.5, strength=1.0)


def loft(p, profile, n=40):
    """A round tube along +X from (x, radius, material) stations."""
    bm, prev, prev_x = p.bm, None, None
    for x, r, mat in profile:
        ring = [bm.verts.new((x, r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)))
                for i in range(n)]
        if prev:
            for i in range(n):
                j = (i + 1) % n
                bm.faces.new((prev[i], prev[j], ring[j], ring[i])).material_index = p.slot(mat)
        else:
            bm.faces.new(ring).material_index = p.slot(mat)
        prev = ring
    bm.faces.new(prev).material_index = p.slot(profile[-1][2])


def lathe(p, x, y, profile, n=48):
    """A turned shape around a vertical axis from (radius, z, material) stations."""
    bm, prev = p.bm, None
    for r, z, mat in profile:
        ring = [bm.verts.new((x + r * math.cos(2 * math.pi * i / n), y + r * math.sin(2 * math.pi * i / n), z))
                for i in range(n)]
        if prev:
            for i in range(n):
                j = (i + 1) % n
                bm.faces.new((prev[i], prev[j], ring[j], ring[i])).material_index = p.slot(mat)
        else:
            bm.faces.new(ring).material_index = p.slot(mat)
        prev = ring
    bm.faces.new(prev).material_index = p.slot(profile[-1][2])


def joint(p, x, r, half):
    """A smooth motor housing, with a shallow cap and screws on top."""
    k = 9
    dome = [(r * (0.62 + 0.38 * math.cos(a)), half * (0.45 + 0.55 * math.sin(a)))
            for a in (math.pi / 2 * i / k for i in range(k + 1))]
    lathe(p, x, 0, [(q, -z, "shell") for q, z in reversed(dome)] + [(q, z, "shell") for q, z in dome])
    c = r * 0.62
    lathe(p, x, 0, [(c * 0.98, half - 0.2, "dark"), (c * 0.98, half + 0.03, "dark"), (c * 0.9, half + 0.03, "dark"),
                    (c * 0.9, half + 0.14, "shell"), (c * 0.82, half + 0.24, "shell"), (0.01, half + 0.3, "shell")])
    for i in range(3):
        a = math.radians(60 + 120 * i)
        bx, by = x + c * 0.6 * math.cos(a), c * 0.6 * math.sin(a)
        p.disc(bx, by, 0.2, half + 0.2, half + 0.31, "dark", n=14)


def seam(x, r, step=0.13):
    """A black gap between two shells."""
    return [(x - 0.14, r, "shell"), (x, r - step, "shell"), (x + 0.02, r - step - 0.12, "dark"),
            (x + 0.34, r - step - 0.12, "dark"), (x + 0.36, r - step, "dark"), (x + 0.5, r, "shell")]


def swept(p, outline, half_width, mat, bevel=0.12, taper=False):
    """Extrude an (outward, up) side profile across X. Used for the claw fingers."""
    before = set(p.bm.verts)
    p.prism(outline, 0, half_width, mat, bevel=bevel, bottom=False)
    half = [v for v in p.bm.verts if v not in before]
    low = min(o[1] for o in outline)
    for v in half:
        o, up, x = v.co
        v.co = Vector((x * min(1, 0.5 + 0.14 * (up - low)) if taper else x, -o, up))
    geom = half + list({f for v in half for f in v.link_faces})
    bmesh.ops.mirror(p.bm, geom=geom, matrix=Matrix.Identity(4), merge_dist=0.0005, axis="X")


def build_arm():
    # Shoulder to elbow. The elbow housing hides the bend, whatever the angle.
    upper = Part("arm_upper")
    loft(upper, [(0, 3.3, "shell"), (5, 3.6, "shell"), *seam(12, 3.45), (24, 3.1, "shell"), *seam(29, 3.05),
                 (33, 3.15, "shell"), (UPPER_L, 3.0, "shell")])
    joint(upper, 0, 4.4, 4.2)
    joint(upper, UPPER_L, 3.75, 3.6)

    # Elbow to wrist: swells out of the elbow, then tapers past a second seam.
    fore = Part("arm_fore")
    loft(fore, [(0, 2.5, "shell"), (3.2, 2.62, "shell"), *seam(4.6, 2.75), (8, 2.8, "shell"), (13, 2.62, "shell"),
                (18, 2.35, "shell"), *seam(20.5, 2.25), (24, 2.12, "shell"), (FORE_L - 1.2, 1.9, "shell"),
                (FORE_L, 1.7, "shell")])
    joint(fore, FORE_L, 2.25, 2.2)
    for x in (9.5, 10.3, 11.1):   # three small screws, as on the shoulder of the real thing
        fore.disc(x, 0, 0.17, 2.6, 2.86 - (x - 9.5) * 0.05, "dark", n=14)

    # Both tools point down with their tip at the origin and the wrist TOOL_L above.
    def mount(p):
        lathe(p, 0, 0, [(1.55, TOOL_L + 0.4, "shell"), (1.7, TOOL_L - 1.6, "shell"), (1.66, TOOL_L - 2.3, "shell"),
                        (1.5, TOOL_L - 2.42, "dark"), (1.5, TOOL_L - 4.2, "dark"), (1.3, TOOL_L - 4.35, "dark")][::-1])
        lathe(p, 0, 0, [(1.72, TOOL_L - 3.7, "dark"), (1.78, TOOL_L - 3.6, "dark"), (1.78, TOOL_L - 3.1, "dark"),
                        (1.72, TOOL_L - 3.0, "dark")])

    claw = Part("tool_claw")
    mount(claw)
    claw.box(-1.0, 1.0, -2.1, 2.1, 5.3, 6.8, "dark", bevel=0.2, corner=0.35)
    claw.box(-1.25, 1.25, -0.8, 0.8, 5.0, 6.4, "dark", bevel=0.15, corner=0.2)
    for side in (-1, 1):
        claw.disc(0, side * 1.72, 0.42, 6.6, 7.05, "metal", bevel=0.08, n=20)

    # One finger, hinged at its origin. The site mirrors it for the other side.
    finger = Part("claw_finger")
    hinge = (1.9, 5.6)
    # The flat inner faces close on the sides of a brick, one unit either side of centre.
    side_view = [(1.0, 0.0), (1.26, 0.0), (1.36, 1.0), (1.66, 2.3), (2.12, 3.8), (2.45, 5.0), (2.4, 5.9),
                 (1.9, 6.2), (1.4, 5.9), (1.35, 4.9), (1.48, 4.0), (1.36, 2.9), (1.12, 1.9), (1.0, 1.35)]
    swept(finger, [(o - hinge[0], u - hinge[1]) for o, u in side_view], 0.8, "dark", taper=True)
    pad = [(0.985, 0.08), (1.05, 0.08), (1.05, 1.25), (0.985, 1.25)]
    swept(finger, [(o - hinge[0], u - hinge[1]) for o, u in pad], 0.32, "metal", bevel=0)

    vacuum = Part("tool_vacuum")
    mount(vacuum)
    lathe(vacuum, 0, 0, [(0.62, 2.6, "metal"), (0.62, 6.7, "metal")], n=28)
    lathe(vacuum, 0, 0, [(0.95, 3.0, "dark"), (1.0, 3.1, "dark"), (1.0, 4.3, "dark"), (0.95, 4.4, "dark")], n=32)
    cup = [(0.95, 0.0), (1.02, 0.05), (0.72, 0.62), (0.98, 0.95), (0.72, 1.3), (0.95, 1.62), (0.7, 2.0), (0.7, 2.7)]
    lathe(vacuum, 0, 0, [(r, z, "accent") for r, z in cup], n=36)
    # Air hose, looping from the wrist to the cup
    vacuum.tube([(-0.9 - 1.5 * math.sin(math.pi * t), 0, 3.7 + 4.6 * t) for t in (i / 16 for i in range(17))],
                0.24, "dark", n=12)
    return [q.finish(ao=2.5) for q in (upper, fore, claw, finger, vacuum)]


def simulate_pile(bricks):
    """Drop loose bricks and keep where they come to rest."""
    sc, rng = bpy.context.scene, random.Random(11)
    spares = [n for n, c in SPARES.items() for _ in range(c)]
    rng.shuffle(spares)
    # The arms can only take bricks with nothing on top. So the pile is laid in reverse: the
    # last brick to be picked goes down first, each in its own arm's part.
    with open(os.path.join(ROOT, "blender/queue.json")) as f:
        queue = json.load(f)
    settle, gap = 130, 10
    frames = settle + gap * len(queue) + 70
    bpy.ops.rigidbody.world_add()
    world = sc.rigidbody_world
    world.collection = bpy.data.collections.new("pile")
    world.substeps_per_frame, world.solver_iterations = 10, 16
    world.point_cache.frame_end = frames
    sc.frame_end = frames
    sc.gravity = (0, 0, -90)

    def body(ob, kind, **kw):
        world.collection.objects.link(ob)
        ob.rigid_body.type = kind
        for k, v in kw.items():
            setattr(ob.rigid_body, k, v)

    walls = []
    for size, loc in (((160, 160, 4), (0, 0, -2)),):
        me = bpy.data.meshes.new("wall")
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Diagonal((*size, 1)))
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new("wall", me)
        ob.location = loc
        sc.collection.objects.link(ob)
        body(ob, "PASSIVE", collision_shape="BOX", friction=0.9)
        walls.append(ob)
    loose = []
    def drop(name, x, y, z, tilt, turn):
        ob = bpy.data.objects.new("loose", bricks[name].data)
        ob.location = (x, y, z)
        ob.rotation_euler = (rng.gauss(0, tilt), rng.gauss(0, tilt), rng.uniform(0, math.tau))
        sc.collection.objects.link(ob)
        body(ob, "ACTIVE", collision_shape="CONVEX_HULL", friction=0.75, restitution=0.0,
             mass=0.5, linear_damping=0.08, angular_damping=0.7, collision_margin=0.0)
        loose.append((name, ob, turn))
        return ob

    for i, name in enumerate(spares):
        drop(name, max(-17, min(17, rng.gauss(0, 9.5))), rng.uniform(-4, 4), 3 + i * 0.5, 0.3, None)
    recent = []
    for k, (name, side, inner, outer) in enumerate(reversed(queue)):
        # Spread the drops out, so bricks land flat instead of tipping off each other.
        spots = [(side * rng.uniform(inner + 0.8, outer - 0.5), rng.uniform(-5.4, 5.4)) for _ in range(60)]
        x, y = max(spots, key=lambda s: min([math.dist(s, d) for d in recent[-26:]] + [99]))
        recent.append((x, y))
        ob = drop(name, x + 600, y + 40 * k, 9, 0.05, len(queue) - 1 - k)
        # Wait far away, appear above the pile, then let go.
        when = settle + gap * k
        ob.rigid_body.kinematic = True
        ob.keyframe_insert("location", frame=1)
        ob.keyframe_insert("rigid_body.kinematic", frame=1)
        ob.location = (x, y, 8.5)
        ob.keyframe_insert("location", frame=when)
        ob.keyframe_insert("rigid_body.kinematic", frame=when + 1)
        ob.rigid_body.kinematic = False
        ob.keyframe_insert("rigid_body.kinematic", frame=when + 2)
        act = ob.animation_data.action
        for layer in act.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    for curve in bag.fcurves:
                        for key in curve.keyframe_points:
                            key.interpolation = "CONSTANT"
    for f in range(1, frames + 1):
        sc.frame_set(f)
    deps, out = bpy.context.evaluated_depsgraph_get(), []
    for name, ob, turn in loose:
        m = ob.evaluated_get(deps).matrix_world
        c, q = m.translation, m.to_quaternion()
        # to Y-up
        if abs(c.x) > 25 or abs(c.y) > 9:
            continue  # rolled too far away
        out.append({"t": name, "p": [round(v, 3) for v in (c.x, c.z, -c.y)],
                    "q": [round(v, 4) for v in (q.x, q.z, -q.y, q.w)],
                    **({} if turn is None else {"n": turn})})
    bpy.ops.rigidbody.world_remove()
    for ob in [o for _, o, _ in loose] + walls:
        bpy.data.objects.remove(ob)
    sc.frame_set(1)
    out.sort(key=lambda b: -b["p"][1])
    return out


def main():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    bricks = {n: build_brick(n, length) for n, length in BRICKS.items()}
    parts = [*bricks.values(), build_plate_stud(), *build_arm()]
    pile = [] if "--no-pile" in sys.argv else simulate_pile(bricks)
    if pile:
        f = open(os.path.join(ROOT, "src/scripts/scene/pile.json"), "w")
        f.write("[\n" + ",\n".join(json.dumps(b, separators=(",", ":")) for b in pile) + "\n]\n")
        f.close()
    bpy.ops.object.select_all(action="DESELECT")
    for ob in parts:
        ob.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=os.path.join(ROOT, "src/scripts/scene/opening.glb"), export_format="GLB",
        use_selection=True, export_apply=True, export_yup=True, export_texcoords=False,
        export_vertex_color="ACTIVE", export_animations=False)
    for ob in parts:
        print(ob.name, len(ob.data.polygons), "faces")
    if pile:
        ys = [b["p"][1] for b in pile]
        kept = {b["n"] for b in pile if "n" in b}
        print("lost", [k for k in range(65) if k not in kept])
        print("pile", len(pile), "height", max(ys), "x", min(b["p"][0] for b in pile), max(b["p"][0] for b in pile))
    if "--blend" in sys.argv:
        for i, ob in enumerate(parts):   # lay the parts out so they are easy to find
            ob.location = (0, -10 * i, 0)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(ROOT, "blender/opening.blend"))


main()
