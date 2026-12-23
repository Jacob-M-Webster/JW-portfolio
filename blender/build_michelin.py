"""Builds the tires for the Michelin scene. Plain tires: no brand marks of any kind.

Run it the same way as build_opening.py. Writes src/scripts/scene/michelin.glb.
"""
import math
import os
import sys

import bpy  # noqa: F401

try:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
except NameError:
    ROOT = os.path.dirname(os.path.dirname(bpy.path.abspath(bpy.context.space_data.text.filepath)))
sys.path.insert(0, os.path.join(ROOT, "blender"))
from parts import Part, clear, export  # noqa: E402

# The site relies on these: see michelin.ts
TIRE_R, TIRE_HOLE, TIRE_H = 3.4, 1.9, 2.4
ROLL_R, ROLL_PITCHES, TREAD_W = 18.0, 36, 12.0


def turned(p, loop, mat, n=72):
    """Turn a closed (radius, z) loop around the vertical axis, like a ring."""
    bm, idx = p.bm, p.slot(mat)
    rings = [[bm.verts.new((r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z))
              for i in range(n)] for r, z in loop]
    for a, b in zip(rings, rings[1:] + rings[:1]):
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((a[i], a[j], b[j], b[i])).material_index = idx


def build_tire():
    """Lying flat on z = 0, so the sidewall faces the camera."""
    p, h = Part("tire"), TIRE_H
    top = [(3.18, h - 0.42), (3.05, h - 0.2), (2.92, h - 0.1), (2.88, h - 0.02), (2.8, h), (2.72, h - 0.02),
           (2.68, h - 0.08), (2.42, h - 0.06), (2.38, h), (2.3, h + 0.02), (2.26, h - 0.05), (2.1, h - 0.12),
           (2.02, h - 0.02), (1.94, h - 0.05), (1.9, h - 0.18)]
    turned(p, top + [(r, h - z) for r, z in reversed(top)], "rubber")
    # Shoulder blocks, where the tread wraps onto the sidewall
    n = 32
    for i in range(n):
        a = 2 * math.pi * i / n
        w = math.pi / n * 0.68
        inner, outer = 2.98, TIRE_R
        outline = [(inner * math.cos(a - w * 0.8), inner * math.sin(a - w * 0.8)),
                   (outer * math.cos(a - w), outer * math.sin(a - w)),
                   (outer * math.cos(a + w), outer * math.sin(a + w)),
                   (inner * math.cos(a + w * 0.8), inner * math.sin(a + w * 0.8))]
        p.prism(outline, 0.16, h - 0.16, "rubber", bevel=0.1)
    return p.finish(ao=0.9, strength=0.9)


def build_tread():
    """One pitch of the giant tire's tread, flat: X is the rolling direction, Y runs along the axle."""
    p, pitch, gap = Part("tread"), 2 * math.pi * ROLL_R / ROLL_PITCHES, 0.42
    ribs = 4
    width = TREAD_W / ribs
    for k in range(ribs):
        y0, y1 = -TREAD_W / 2 + k * width + gap / 2, -TREAD_W / 2 + (k + 1) * width - gap / 2
        slant = 0.7 if k % 2 else -0.7
        shift = pitch / 2 if k in (1, 2) else 0
        # Each block is split by a thin cut, like the sipes on a real tire
        for part in (0, 1):
            half = (pitch - gap) / 2
            x0 = -pitch / 2 + gap / 2 + part * half + (0.05 if part else 0) + shift
            x1 = x0 + half - 0.05
            p.prism([(x0 - slant / 2, y0), (x1 - slant / 2, y0), (x1 + slant / 2, y1), (x0 + slant / 2, y1)],
                    -0.3, 0.9, "rubber", bevel=0.12)
    return p.finish(ao=1.0, strength=0.9)


clear()
export([build_tire(), build_tread()], os.path.join(ROOT, "src/scripts/scene/michelin.glb"))
