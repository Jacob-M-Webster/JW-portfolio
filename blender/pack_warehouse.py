"""Packs the renders from render_warehouse.py into the images the site loads. Needs Pillow and NumPy.

    python blender/pack_warehouse.py RENDER_DIR

For each shape, wide and tall: one picture of the unlit warehouse, and one sheet holding the light
from every pair of bays, nearest first, left to right then down.
"""
import glob
import os
import sys

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "src/scripts/scene/warehouse")
COLUMNS = {"wide": 2, "tall": 5}


def glow(im):
    """Add a soft bloom around the bright check marks."""
    a = np.asarray(im, dtype=np.float32) / 255
    bright = np.clip((a.max(axis=2, keepdims=True) - 0.72) / 0.28, 0, 1) * a
    src = Image.fromarray((bright * 255).astype("uint8"))
    out = a
    for radius, gain in ((im.width / 260, 0.45), (im.width / 60, 0.55)):
        out = out + gain * np.asarray(src.filter(ImageFilter.GaussianBlur(radius)), dtype=np.float32) / 255
    return Image.fromarray((np.clip(out, 0, 1) * 255).astype("uint8"))


os.makedirs(OUT, exist_ok=True)
for shape, columns in COLUMNS.items():
    base = os.path.join(sys.argv[1], f"{shape}_base.png")
    if not os.path.exists(base):
        continue
    Image.open(base).convert("RGB").save(os.path.join(OUT, f"{shape}.webp"), quality=84, method=6)
    lights = [glow(Image.open(f).convert("RGB")) for f in sorted(glob.glob(os.path.join(sys.argv[1], f"{shape}_light_*.png")))]
    w, h = lights[0].size
    sheet = Image.new("RGB", (w * columns, h * (len(lights) // columns)))
    for i, im in enumerate(lights):
        sheet.paste(im, (i % columns * w, i // columns * h))
    sheet.save(os.path.join(OUT, f"{shape}_lights.webp"), quality=80, method=6)
    for name in (f"{shape}.webp", f"{shape}_lights.webp"):
        print(name, os.path.getsize(os.path.join(OUT, name)) // 1024, "KB")
