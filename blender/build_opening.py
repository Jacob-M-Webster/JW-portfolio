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
from mathutils import Matrix

try:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
except NameError:
    ROOT = bpy.path.abspath("//..")
if not os.path.isdir(os.path.join(ROOT, "blender")) and bpy.context.space_data:
    text = getattr(bpy.context.space_data, "text", None)
    if text and text.filepath:
        ROOT = os.path.dirname(os.path.dirname(bpy.path.abspath(text.filepath)))

sys.path.insert(0, os.path.join(ROOT, "blender"))
from parts import build_arm, build_brick, build_plate_stud, clear, export  # noqa: E402

BRICKS = {"brick_2x2": 2, "brick_2x4": 4, "brick_2x6": 6}
SPARES = {"brick_2x2": 14, "brick_2x4": 26, "brick_2x6": 14}   # never picked, so they lie underneath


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
    clear()
    bricks = {n: build_brick(n, length) for n, length in BRICKS.items()}
    parts = [*bricks.values(), build_plate_stud(), *build_arm()]
    pile = [] if "--no-pile" in sys.argv else simulate_pile(bricks)
    if pile:
        f = open(os.path.join(ROOT, "src/scripts/scene/pile.json"), "w")
        f.write("[\n" + ",\n".join(json.dumps(b, separators=(",", ":")) for b in pile) + "\n]\n")
        f.close()
    export(parts, os.path.join(ROOT, "src/scripts/scene/opening.glb"))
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
