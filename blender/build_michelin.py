"""Builds the tread of the giant tire in the Michelin scene. No brand marks of any kind.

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
ROLL_R, ROLL_PITCHES, TREAD_W = 18.0, 36, 12.0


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
export([build_tread()], os.path.join(ROOT, "src/scripts/scene/michelin.glb"))
