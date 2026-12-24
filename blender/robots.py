"""The lab's Spot and the Caelus-style drone, modeled from photos, with worn, matte, real-world materials.

Forward is +Y, units are meters. No logos. Used by render_c4is.py.
"""
import math

import bpy  # first: it makes the modules below importable
import bmesh
from mathutils import Matrix, Vector

from parts import Part, lathe

HIP_Y, HIP_Z, THIGH, SHIN, LEG_X = 0.3, 0.55, 0.33, 0.35, 0.185
HEAD = (0, -0.14, HIP_Z + 0.24)


# ---------- materials ----------
class Nodes:
    """Short names for wiring up a material."""

    def __init__(self, name):
        self.mat = bpy.data.materials.new(name)
        self.mat.use_nodes = True
        self.tree = self.mat.node_tree
        self.bsdf = next(n for n in self.tree.nodes if n.type == "BSDF_PRINCIPLED")

    def new(self, kind): return self.tree.nodes.new("ShaderNode" + kind)

    def plug(self, value, socket):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        else:
            socket.default_value = value

    def math(self, op, a, b=0.0, clamp=False):
        n = self.new("Math")
        n.operation, n.use_clamp = op, clamp
        self.plug(a, n.inputs[0])
        self.plug(b, n.inputs[1])
        return n.outputs[0]

    def vec(self, op, a, b):
        n = self.new("VectorMath")
        n.operation = op
        self.plug(a, n.inputs[0])
        self.plug(b, n.inputs["Scale"] if op == "SCALE" else n.inputs[1])
        return n.outputs["Value" if op == "DOT_PRODUCT" else "Vector"]

    def ramp(self, v, a, b, lo=0.0, hi=1.0):
        n = self.new("MapRange")
        n.interpolation_type = "SMOOTHSTEP"
        for socket, x in (("Value", v), ("From Min", a), ("From Max", b), ("To Min", lo), ("To Max", hi)):
            self.plug(x, n.inputs[socket])
        return n.outputs[0]

    def noise(self, where, scale, detail=6.0, rough=0.6):
        n = self.new("TexNoise")
        self.plug(where, n.inputs["Vector"])
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value, n.inputs["Roughness"].default_value = scale, detail, rough
        return n.outputs[0]

    def blend(self, a, b, f):
        """From color a to color b."""
        return self.vec("ADD", a, self.vec("SCALE", self.vec("SUBTRACT", b, a), f))


def real(name, color, rough, metal=0.0, vary=0.18, grain=0.0, wear=None, amount=0.5, chips=0.0, dust=0.12, pattern=None, spec=0.4):
    """A used surface: uneven color and sheen, fine grain, dust on top, and paint worn through at the edges."""
    n = Nodes(name)
    info, tc, geo = n.new("ObjectInfo"), n.new("TexCoord"), n.new("NewGeometry")
    shift = n.new("CombineXYZ")
    for i in range(3):
        n.plug(n.math("MULTIPLY", info.outputs["Random"], 7.3 + 3 * i), shift.inputs[i])
    raw = tc.outputs["Object"]
    at = n.vec("ADD", raw, shift.outputs[0])
    broad, fine = n.noise(at, 9, 8), n.noise(at, 70, 5)
    # Hairline scratches: noise stretched one way
    scratch = n.ramp(n.noise(n.vec("MULTIPLY", at, (260, 14, 260)), 1, 3), 0.62, 0.72)

    base = n.new("RGB")
    base.outputs[0].default_value = (*color, 1)
    c = n.vec("SCALE", base.outputs[0], n.ramp(broad, 0.3, 0.7, 1 - vary, 1 + vary))
    r = n.math("ADD", n.ramp(broad, 0.3, 0.7, rough - 0.09, rough + 0.09), n.ramp(fine, 0.35, 0.65, -0.05, 0.05))
    r = n.math("ADD", r, n.math("MULTIPLY", scratch, 0.12))
    height = n.math("MULTIPLY", n.noise(at, 1100, 2), grain)

    if pattern:
        sep = n.new("SeparateXYZ")
        n.plug(raw, sep.inputs[0])
        x, y, z = sep.outputs
        if pattern == "ribs":        # ribbed carbon wrap, as on the legs
            s = n.math("SINE", n.math("MULTIPLY", n.math("ADD", n.math("MULTIPLY", y, 0.55), z), 2 * math.pi / 0.0052))
            f = n.ramp(s, -0.7, 0.7)
            height = n.math("ADD", height, n.math("MULTIPLY", f, 0.9))
        else:                        # woven carbon, or a punched metal grille
            pitch = 0.0036 if pattern == "twill" else 0.0044
            k = 2 * math.pi / pitch
            u, v = n.math("ADD", x, y), n.math("ADD", z, n.math("MULTIPLY", n.math("SUBTRACT", x, y), 1.0))
            if pattern == "mesh":
                u, v = x, z
            s = n.math("MULTIPLY", n.math("SINE", n.math("MULTIPLY", u, k)), n.math("SINE", n.math("MULTIPLY", v, k)))
            f = n.ramp(s, -0.25, 0.25) if pattern == "twill" else n.ramp(s, 0.35, 0.1)
            height = n.math("ADD", height, n.math("MULTIPLY", f, 0.12 if pattern == "twill" else 1.0))
        c = n.vec("SCALE", c, n.math("ADD", 0.5 if pattern != "mesh" else 0.05, n.math("MULTIPLY", f, 0.8)))

    if wear:
        b = n.new("Bevel")
        b.samples = 4
        b.inputs["Radius"].default_value = 0.0045
        edge = n.math("SUBTRACT", 1.0, n.vec("DOT_PRODUCT", b.outputs[0], geo.outputs["Normal"]))
        mask = n.math("MULTIPLY", n.ramp(edge, 0.015, 0.12), n.ramp(n.noise(at, 38, 9, 0.72), 0.66 - 0.2 * amount, 0.70 - 0.2 * amount))
        if chips:
            mask = n.math("MAXIMUM", mask, n.ramp(n.noise(at, 11, 12, 0.7), 0.76 - chips, 0.768 - chips))
        under = n.new("RGB")
        under.outputs[0].default_value = (*wear, 1)
        c = n.blend(c, n.vec("SCALE", under.outputs[0], n.ramp(fine, 0.3, 0.7, 0.6, 1.1)), mask)
        height = n.math("SUBTRACT", height, n.math("MULTIPLY", mask, 0.7))
        r = n.math("ADD", r, n.math("MULTIPLY", mask, 0.1))

    if dust:
        sep = n.new("SeparateXYZ")
        n.plug(geo.outputs["Normal"], sep.inputs[0])
        d = n.math("MULTIPLY", n.math("ADD", n.ramp(sep.outputs[2], 0.1, 1.0), 0.22), n.ramp(n.noise(at, 22, 9, 0.7), 0.35, 0.72, 0.1, dust * 2))
        grey = n.new("RGB")
        grey.outputs[0].default_value = (0.17, 0.16, 0.145, 1)
        c = n.blend(c, grey.outputs[0], d)
        r = n.math("ADD", r, n.math("MULTIPLY", d, 0.5), clamp=True)

    bump = n.new("Bump")
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.5, 0.0006
    n.plug(height, bump.inputs["Height"])
    n.plug(bump.outputs[0], n.bsdf.inputs["Normal"])
    n.plug(c, n.bsdf.inputs["Base Color"])
    n.plug(r, n.bsdf.inputs["Roughness"])
    n.bsdf.inputs["Metallic"].default_value = metal
    n.bsdf.inputs["Specular IOR Level"].default_value = spec
    return n.mat


def simple(name, color, rough=0.5, metal=0.0, glow=0.0, coat=0.0):
    n = Nodes(name)
    i = n.bsdf.inputs
    i["Base Color"].default_value = i["Emission Color"].default_value = (*color, 1)
    i["Roughness"].default_value, i["Metallic"].default_value = rough, metal
    i["Emission Strength"].default_value, i["Coat Weight"].default_value, i["Coat Roughness"].default_value = glow, coat, 0.03
    return n.mat


def materials():
    spot_yellow = (0.5, 0.27, 0.025)
    return {
        # Vinyl wrap over Spot's original yellow, which shows wherever it is chipped
        "garnet": real("garnet", (0.082, 0.0085, 0.012), 0.5, vary=0.2, grain=0.35, wear=spot_yellow, amount=0.75, chips=0.03, dust=0.07),
        "band": real("band", (0.07, 0.008, 0.012), 0.72, vary=0.2, grain=0.8, dust=0.1),
        "ribs": real("ribs", (0.0085, 0.0088, 0.0095), 0.36, vary=0.25, wear=spot_yellow, amount=0.2, chips=0.09, dust=0.07, pattern="ribs"),
        "twill": real("twill", (0.012, 0.0122, 0.013), 0.34, vary=0.15, dust=0.04, pattern="twill"),
        "mesh": real("mesh", (0.035, 0.035, 0.037), 0.55, metal=0.3, dust=0.05, pattern="mesh"),
        "black": real("black", (0.0085, 0.0085, 0.009), 0.5, vary=0.25, grain=0.7, wear=(0.055, 0.055, 0.056), amount=0.7, dust=0.06),
        "molded": real("molded", (0.0105, 0.0106, 0.0112), 0.56, vary=0.25, grain=1.0, wear=(0.06, 0.06, 0.06), amount=0.6, dust=0.08),
        "rubber": real("rubber", (0.008, 0.008, 0.008), 0.8, vary=0.3, grain=1.0, dust=0.14, spec=0.25),
        "cable": real("cable", (0.012, 0.012, 0.013), 0.5, vary=0.3, dust=0.08),
        "conduit": real("conduit", (0.2, 0.205, 0.21), 0.6, vary=0.15, dust=0.1),
        "metal": real("metal", (0.33, 0.33, 0.335), 0.36, metal=1.0, vary=0.12, dust=0.05),
        "sleeve": real("sleeve", (0.27, 0.225, 0.15), 0.36, metal=1.0, vary=0.3, dust=0.07),
        "copper": real("copper", (0.42, 0.16, 0.06), 0.4, metal=1.0, vary=0.2, dust=0.03),
        "screw": real("screw", (0.07, 0.07, 0.072), 0.38, metal=0.9, vary=0.2, dust=0.05),
        "yellow": real("yellow", (0.5, 0.27, 0.025), 0.5, vary=0.15, grain=0.4, wear=(0.05, 0.04, 0.03), amount=0.4, dust=0.14),
        "blue": real("blue", (0.012, 0.09, 0.27), 0.45, metal=0.4, dust=0.03),
        "paper": real("paper", (0.5, 0.5, 0.48), 0.7, dust=0.1),
        "shell": real("shell", (0.17, 0.172, 0.175), 0.46, vary=0.1, grain=0.45, wear=(0.42, 0.42, 0.42), amount=0.3, dust=0.05),
        "prop": real("prop", (0.03, 0.03, 0.032), 0.42, vary=0.1, dust=0.08),
        "red_wire": simple("red_wire", (0.2, 0.01, 0.008), 0.5), "dark": simple("dark", (0.004, 0.004, 0.004), 0.9),
        "glass": simple("glass", (0.006, 0.006, 0.008), 0.08), "lens": simple("lens", (0.004, 0.028, 0.03), 0.04, metal=0.35, coat=1.0),
        "green": simple("green", (0.12, 0.75, 0.2), 0.5, glow=0.9), "red": simple("red", (0.8, 0.03, 0.012), 0.5, glow=1.4),
        "white": simple("white", (0.85, 0.85, 0.8), 0.5, glow=0.9),
    }


# ---------- building blocks ----------
def finish(p, mats, parent=None, sharp=38, bevel=0.0012):
    me = bpy.data.meshes.new(p.name)
    bmesh.ops.recalc_face_normals(p.bm, faces=p.bm.faces)
    for f in p.bm.faces:
        f.smooth = True
    for e in p.bm.edges:
        e.smooth = len(e.link_faces) == 2 and e.calc_face_angle(0) < math.radians(sharp)
    p.bm.to_mesh(me)
    p.bm.free()
    for m in p.mats:
        me.materials.append(mats[m])
    ob = bpy.data.objects.new(p.name, me)
    bpy.context.scene.collection.objects.link(ob)
    if bevel:   # nothing real has a perfectly sharp edge
        b = ob.modifiers.new("Edges", "BEVEL")
        b.width, b.segments, b.limit_method, b.angle_limit = bevel, 2, "ANGLE", math.radians(max(8, sharp - 4))
    ob.modifiers.new("Normals", "WEIGHTED_NORMAL").keep_sharp = True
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
ALONG_Y = Matrix(((0, 1, 0, 0), (0, 0, 1, 0), (1, 0, 0, 0), (0, 0, 0, 1)))       # turned shapes run toward +Y


def spline(keys, t):
    """A smooth curve through (position, values) keys."""
    if t <= keys[0][0]: return list(keys[0][1])
    if t >= keys[-1][0]: return list(keys[-1][1])
    i = max(k for k in range(len(keys)) if keys[k][0] <= t)
    t0, t1 = keys[i][0], keys[i + 1][0]
    u, d = (t - t0) / (t1 - t0), t1 - t0

    def slope(k, j):
        a, b = max(0, k - 1), min(len(keys) - 1, k + 1)
        return (keys[b][1][j] - keys[a][1][j]) / (keys[b][0] - keys[a][0])
    return [(2 * u**3 - 3 * u**2 + 1) * keys[i][1][j] + (u**3 - 2 * u**2 + u) * d * slope(i, j)
            + (-2 * u**3 + 3 * u**2) * keys[i + 1][1][j] + (u**3 - u**2) * d * slope(i + 1, j) for j in range(len(keys[0][1]))]


def oval(hw, hd, e=2.0, n=44):
    """A rounded outline. e = 2 is an ellipse, higher is closer to a rectangle."""
    out = []
    for k in range(n):
        a = 2 * math.pi * (k + 0.5) / n
        c, s = math.cos(a), math.sin(a)
        out.append((hw * math.copysign(abs(c) ** (2 / e), c), hd * math.copysign(abs(s) ** (2 / e), s)))
    return out


def skin(p, rings, mat, caps=(True, True)):
    """Cover a stack of outlines. mat is a name, or a function from the ring number to a name."""
    vs = [[p.bm.verts.new(v) for v in ring] for ring in rings]
    pick = mat if callable(mat) else lambda i: mat
    n = len(vs[0])
    for i, (a, b) in enumerate(zip(vs, vs[1:])):
        slot = p.slot(pick(i))
        for k in range(n):
            p.bm.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k])).material_index = slot
    if caps[0]:
        p.bm.faces.new(vs[0][::-1]).material_index = p.slot(pick(0))
    if caps[1]:
        p.bm.faces.new(vs[-1]).material_index = p.slot(pick(len(vs) - 2))


def ribbed(p, path, r, mat, pitch=0.007, depth=0.1, n=14):
    """A cable in spiral wrap, or a corrugated hose: a tube whose thickness ripples along its length."""
    keys = [(i, tuple(v)) for i, v in enumerate(path)]
    raw = [Vector(spline(keys, i * (len(path) - 1) / 240)) for i in range(241)]
    run = [0.0]
    for a, b in zip(raw, raw[1:]):
        run.append(run[-1] + (b - a).length)
    steps, pts, j = max(12, int(run[-1] / pitch * 4)), [], 0
    for i in range(steps + 1):
        want = run[-1] * i / steps
        while j < len(run) - 2 and run[j + 1] < want:
            j += 1
        pts.append(raw[j].lerp(raw[j + 1], (want - run[j]) / max(1e-9, run[j + 1] - run[j])))
    rings, side = [], None
    for i, c in enumerate(pts):
        d = (pts[min(i + 1, steps)] - pts[max(i - 1, 0)]).normalized()
        side = (d.cross(Vector((0.3, 0.2, 1))) if side is None else side - d * side.dot(d)).normalized()
        up, q = side.cross(d), r * (1 if i % 4 in (0, 1) else 1 - depth)
        rings.append([c + q * (math.cos(2 * math.pi * k / n) * side + math.sin(2 * math.pi * k / n) * up) for k in range(n)])
    skin(p, rings, mat)


def screw(p, x, y, z, r=0.0045):
    p.disc(x, y, r, z, z + r * 0.45, "screw", bevel=r * 0.15, n=18)
    p.disc(x, y, r * 0.5, z + r * 0.45, z + r * 0.47, "dark", n=6)


def fins(p, r0, r1, z0, z1, count, mat):
    """A stack of round cooling fins around the vertical axis."""
    step = (z1 - z0) / count
    prof = []
    for k in range(count):
        z = z0 + k * step
        prof += [(r0, z, mat), (r1, z + step * 0.08, mat), (r1, z + step * 0.5, mat), (r0, z + step * 0.58, mat)]
    lathe(p, 0, 0, prof, n=44)


# ---------- Spot ----------
def build_spot(M):
    root = empty("spot")
    p = Part("spot_body")

    # Trunk: a wrapped shell with panel gaps, over a molded black belly
    keys = [(-0.455, (0.09, 0.05)), (-0.44, (0.108, 0.064)), (-0.3, (0.112, 0.068)), (0.0, (0.112, 0.068)), (0.3, (0.113, 0.07)), (0.4, (0.11, 0.068))]
    gaps, rings, spots_ = (-0.405, -0.19, 0.17), [], []
    y = -0.455
    while y <= 0.4001:
        spots_.append((y, 1.0))
        y += 0.0095
    for g in gaps:
        spots_ += [(g - 0.0016, 1.0), (g - 0.0012, 0.965), (g + 0.0012, 0.965), (g + 0.0016, 1.0)]
    for y, k in sorted(spots_):
        hw, hz = spline(keys, y)
        rings.append([(a * k, y, HIP_Z + 0.004 + b * k) for a, b in oval(hw, hz, 5)])
    skin(p, rings, "garnet")
    rings = [[(a, y, HIP_Z - 0.055 + b) for a, b in oval(0.1, 0.035, 5)] for y in (-0.43, -0.42, 0.0, 0.38, 0.39)]
    skin(p, rings, "molded")
    for s in (-1, 1):
        with Turned(p, at(s * 0.1125, 0, HIP_Z) @ FACE_SIDE @ Matrix.Scale(s, 4, (0, 0, 1))):
            for y in (-0.178, 0.045):      # yellow grips, each with three slots
                p.box(y, y + 0.108, 0.006, 0.052, -0.002, 0.0042, "yellow", bevel=0.002, corner=0.012)
                for k in range(3):
                    p.box(y + 0.011 + k * 0.031, y + 0.034 + k * 0.031, 0.015, 0.043, 0.004, 0.0047, "dark", corner=0.005)
            p.box(-0.175, 0.15, -0.045, -0.006, -0.002, 0.0016, "black", bevel=0.001, corner=0.006)   # side panel
            for y in (-0.165, -0.06, 0.05, 0.14):
                screw(p, y, -0.0255, 0.0016, 0.0035)
            for y in (-0.385, -0.215, -0.03, 0.2, 0.35):
                screw(p, y, 0.03, -0.0006, 0.004)
    # Tail
    rings = [[(a, y, HIP_Z + 0.005 + b) for a, b in oval(w, h, 5)] for y, w, h in
             ((-0.45, 0.1, 0.066), (-0.49, 0.098, 0.064), (-0.503, 0.09, 0.056), (-0.506, 0.075, 0.042), (-0.499, 0.072, 0.039))]
    skin(p, rings, lambda i: "garnet" if i < 3 else "molded")
    with Turned(p, at(0, -0.499, 0) @ FACE_FRONT @ Matrix.Scale(-1, 4, (0, 0, 1))):
        for k in range(6):
            p.box(-0.055, 0.055, HIP_Z - 0.022 + k * 0.0105, HIP_Z - 0.017 + k * 0.0105, 0, 0.003, "molded")

    # Face: a thick wrapped frame around a slanted opening, with the cameras set back inside
    slant = 0.2

    def frame(y, hw, hz, e, k=0.0, dx=0.0):
        return [(a + dx + k * b, y, HIP_Z - 0.014 + b) for a, b in oval(hw, hz, e, 64)]
    rings = [frame(0.395, 0.116, 0.098, 5), frame(0.402, 0.124, 0.107, 5), frame(0.44, 0.128, 0.114, 5.5), frame(0.488, 0.126, 0.112, 5.5),
             frame(0.498, 0.121, 0.107, 5.5), frame(0.502, 0.112, 0.098, 5.5, 0.05), frame(0.5025, 0.085, 0.083, 7, slant, -0.012),
             frame(0.499, 0.081, 0.079, 7, slant, -0.012), frame(0.474, 0.077, 0.075, 7, slant, -0.012), frame(0.473, 0.074, 0.072, 7, slant, -0.012)]
    skin(p, rings, lambda i: "garnet" if i < 8 else "mesh")
    lean = at(0, 0.473, HIP_Z - 0.014) @ FACE_FRONT @ Matrix(((1, slant, 0, -0.012), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))
    with Turned(p, lean):
        p.box(-0.066, -0.022, -0.066, 0.066, 0, 0.011, "yellow", bevel=0.003, corner=0.012)
        for k in range(4):
            z = -0.0465 + k * 0.031
            p.box(-0.056, -0.032, z - 0.0115, z + 0.0115, 0.011, 0.0128, "black", bevel=0.001, corner=0.004)
            p.box(-0.053, -0.035, z - 0.0088, z + 0.0088, 0.0128, 0.0132, "glass", corner=0.003)
            p.disc(-0.044, z, 0.0062, 0.0132, 0.0142, "black", bevel=0.0006, n=26)
            p.disc(-0.044, z, 0.0042, 0.0142, 0.0145, "lens", n=22)
        p.box(0.052, 0.061, -0.064, 0.064, 0, 0.009, "yellow", bevel=0.002, corner=0.004)
    with Turned(p, at(0.1035, 0.5, HIP_Z - 0.012) @ FACE_FRONT @ Matrix.Rotation(-0.12, 4, "Z")):
        p.box(-0.0072, 0.0072, -0.035, 0.035, -0.003, 0.0022, "black", corner=0.006)
        p.box(-0.005, 0.005, -0.032, 0.032, 0.0022, 0.0032, "green", corner=0.0045)
    # The rubber flap over the top of the face
    rings = [[(a, y, z + b) for a, b in oval(0.098, 0.0022, 6)] for y, z in
             ((0.24, HIP_Z + 0.084), (0.34, HIP_Z + 0.09), (0.42, HIP_Z + 0.098), (0.46, HIP_Z + 0.099), (0.487, HIP_Z + 0.094))]
    skin(p, rings, "rubber")

    # Hips: dark motor housings joined to the body by ribbed metal sleeves
    for y in (-HIP_Y, HIP_Y):
        for s in (-1, 1):
            with Turned(p, at(0, y, HIP_Z) @ FACE_SIDE @ Matrix.Scale(s, 4, (0, 0, 1))):
                lathe(p, 0, 0, [(0.058, 0.088, "molded"), (0.06, 0.092, "molded"), (0.06, 0.108, "molded"), (0.06, 0.111, "molded")], n=44)
                fins(p, 0.047, 0.0535, 0.109, 0.15, 7, "sleeve")
        # Grey corrugated hose looping from trunk to hip
        for s in (-1, 1):
            f = 1 if y > 0 else -1
            ribbed(p, [(s * 0.1, y - f * 0.07, HIP_Z + 0.02), (s * 0.135, y - f * 0.085, HIP_Z - 0.005), (s * 0.155, y - f * 0.075, HIP_Z - 0.05),
                       (s * 0.15, y - f * 0.03, HIP_Z - 0.075), (s * 0.135, y, HIP_Z - 0.06)], 0.0075, "conduit", 0.005, 0.12)

    # On its back: a rail, the computer with its plugs, and a second box
    top = HIP_Z + 0.072
    p.box(-0.088, 0.088, -0.4, 0.25, top, top + 0.012, "black", bevel=0.002, corner=0.006)
    for x in (-0.078, 0.078):
        for y in (-0.38, -0.24, -0.1, 0.04, 0.2):
            screw(p, x, y, top + 0.012, 0.004)
    b = top + 0.012
    p.box(-0.08, 0.08, -0.2, -0.02, b, b + 0.044, "molded", bevel=0.005, corner=0.008)
    for k in range(9):
        p.box(-0.066 + k * 0.0125, -0.06 + k * 0.0125, -0.19, -0.1, b + 0.044, b + 0.049, "molded", bevel=0.001)
    p.box(0.02, 0.056, -0.08, -0.045, b + 0.044, b + 0.0446, "paper")
    p.box(-0.07, 0.05, 0.0, 0.09, b, b + 0.03, "black", bevel=0.004, corner=0.006)
    with Turned(p, at(0.08, 0, b) @ FACE_SIDE):
        for k, y in enumerate((-0.18, -0.145, -0.11, -0.06)):
            p.disc(y, 0.022, 0.0095, 0, 0.007, "screw", bevel=0.001, n=24)
            p.disc(y, 0.022, 0.0065, 0.007, 0.016, "cable", bevel=0.001, n=20)
    # Scanner in its cage
    sy = -0.31
    p.box(-0.075, 0.075, sy - 0.07, sy + 0.07, b, b + 0.016, "black", bevel=0.003, corner=0.02)
    lathe(p, 0, sy, [(0.05, b + 0.016, "metal"), (0.052, b + 0.018, "metal"), (0.052, b + 0.036, "metal"), (0.0505, b + 0.037, "glass"),
                     (0.0505, b + 0.076, "glass"), (0.052, b + 0.077, "metal"), (0.052, b + 0.094, "metal"), (0.05, b + 0.096, "metal")], n=56)
    lathe(p, 0, sy, [(0.06, b + 0.112, "molded"), (0.077, b + 0.113, "molded"), (0.0785, b + 0.116, "molded"), (0.0775, b + 0.172, "molded"),
                     (0.074, b + 0.177, "molded"), (0.04, b + 0.179, "molded")], n=56)
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        c, s = 0.068 * math.cos(a), 0.068 * math.sin(a)
        p.disc(c, sy + s, 0.0055, b + 0.014, b + 0.114, "black", n=18)
        screw(p, 0.055 * math.cos(a), sy + 0.055 * math.sin(a), b + 0.178, 0.004)

    # Arm base: turntable, a leather collar with its ring, then the shoulder motor
    ty = 0.17
    with Turned(p, at(0, ty, 0)):
        lathe(p, 0, 0, [(0.08, b - 0.004, "black"), (0.088, b, "black"), (0.088, b + 0.012, "black"), (0.08, b + 0.014, "black"), (0.078, b + 0.042, "black"),
                        (0.07, b + 0.05, "black")], n=56)
        lathe(p, 0, 0, [(0.0835, b + 0.014, "band"), (0.086, b + 0.016, "band"), (0.0862, b + 0.036, "band"), (0.0838, b + 0.038, "band")], n=64)
        for k in range(16):
            a = 2 * math.pi * k / 16
            with Turned(p, Matrix.Rotation(a, 4, "Z") @ at(0.0858, 0, b + 0.026) @ FACE_SIDE):
                p.disc(0, 0, 0.0028, 0, 0.0016, "metal", bevel=0.0005, n=16)
    hoop = [Vector((0.09, ty + 0.02, b + 0.016)) + Vector((0.004, 0.017 * math.cos(a), 0.017 * math.sin(a))) for a in (2 * math.pi * k / 24 for k in range(25))]
    p.tube(hoop, 0.0021, "metal", n=10)
    sz = b + 0.092
    p.box(-0.05, 0.05, ty - 0.055, ty + 0.055, b + 0.045, sz + 0.03, "molded", bevel=0.01, corner=0.02)
    for s in (-1, 1):
        with Turned(p, at(0, ty, sz) @ FACE_SIDE @ Matrix.Scale(s, 4, (0, 0, 1))):
            fins(p, 0.049, 0.057, 0.048, 0.092, 6, "black")
            cap = [(0.054 * math.cos(math.pi / 5 * k + 0.3), 0.054 * math.sin(math.pi / 5 * k + 0.3)) for k in range(10)]
            p.prism(cap, 0.09, 0.112, "molded", bevel=0.006)
            for k in range(5):
                a = 2 * math.pi * k / 5 + 0.3
                screw(p, 0.042 * math.cos(a), 0.042 * math.sin(a), 0.112, 0.0034)
    # Upper arm, lying back to the elbow
    with Turned(p, at(0.03, 0, sz + 0.004) @ ALONG_Y):
        lathe(p, 0, 0, [(0.024, -0.14, "molded"), (0.03, -0.136, "molded"), (0.03, -0.09, "molded"), (0.0285, -0.089, "garnet"), (0.0285, 0.05, "garnet"),
                        (0.031, 0.051, "molded"), (0.031, 0.12, "molded")], n=40)
    ey, ez = HEAD[1], HEAD[2]
    for s in (-1, 1):
        with Turned(p, at(0, ey, ez) @ FACE_SIDE @ Matrix.Scale(s, 4, (0, 0, 1))):
            lathe(p, 0, 0, [(0.05, 0.0, "molded"), (0.051, 0.05, "molded"), (0.049, 0.062, "molded"), (0.04, 0.066, "molded"), (0.02, 0.0665, "molded")], n=44)
            for k in range(6):
                a = 2 * math.pi * k / 6
                screw(p, 0.034 * math.cos(a), 0.034 * math.sin(a), 0.066, 0.003)
    # Cable bundles in spiral wrap
    ribbed(p, [(0.05, -0.2, b + 0.03), (0.085, -0.19, b + 0.09), (0.082, -0.15, b + 0.2), (0.05, -0.06, b + 0.238), (0.055, 0.03, b + 0.225),
               (0.085, 0.09, b + 0.17), (0.105, 0.1, b + 0.09), (0.1, 0.07, b + 0.03), (0.075, 0.02, b + 0.02)], 0.0085, "cable", 0.008, 0.13)
    ribbed(p, [(-0.06, -0.1, b + 0.05), (-0.09, -0.06, b + 0.11), (-0.088, 0.04, b + 0.17), (-0.1, 0.12, b + 0.17), (-0.115, 0.2, b + 0.13),
               (-0.09, 0.26, b + 0.13), (-0.06, 0.29, b + 0.16)], 0.0075, "cable", 0.008, 0.13)
    ribbed(p, [(0.088, -0.06, b + 0.022), (0.115, -0.02, b + 0.03), (0.118, 0.06, b + 0.05), (0.11, 0.13, b + 0.1), (0.1, 0.2, b + 0.14)], 0.0055, "cable", 0.007, 0.1)
    finish(p, M, root)

    # Forearm, claw and thermal camera, hinged at the elbow so the "head" can look up
    head = empty("head", root)
    head.location = HEAD
    p = Part("spot_head")
    with Turned(p, at(0, 0, 0.035) @ ALONG_Y):
        lathe(p, 0, 0, [(0.03, -0.05, "molded"), (0.046, -0.04, "molded"), (0.049, -0.02, "molded"), (0.049, 0.018, "molded"), (0.0465, 0.0185, "dark"),
                        (0.0465, 0.0205, "dark"), (0.0475, 0.021, "garnet"), (0.0485, 0.03, "garnet"), (0.0485, 0.196, "garnet"), (0.047, 0.2, "garnet"),
                        (0.045, 0.2005, "dark"), (0.045, 0.203, "dark"), (0.0495, 0.2035, "molded"), (0.0495, 0.236, "molded")], n=52)
        with Turned(p, at(0, 0, 0.236)):
            fins(p, 0.0435, 0.0495, 0, 0.042, 7, "molded")
        lathe(p, 0, 0, [(0.049, 0.278, "garnet"), (0.0515, 0.281, "garnet"), (0.0515, 0.338, "garnet"), (0.05, 0.341, "garnet"), (0.047, 0.3415, "dark"),
                        (0.047, 0.344, "dark"), (0.0525, 0.3445, "molded"), (0.0525, 0.366, "molded"), (0.048, 0.368, "molded")], n=52)
    for k in range(4):
        with Turned(p, at(0, 0.0, 0.035) @ Matrix.Rotation(k * math.pi / 2 + math.pi / 4, 4, "Y") @ at(0, 0, 0.0485)):
            for y in (0.045, 0.18, 0.3):
                screw(p, 0, y, -0.0006 + (0.003 if y > 0.25 else 0), 0.0034)
    # Wrist plates
    for s in (-1, 1):
        with Turned(p, at(s * 0.05, 0, 0) @ FACE_SIDE @ Matrix.Scale(s, 4, (0, 0, 1))):
            p.box(0.352, 0.425, -0.085, 0.072, -0.004, 0.006, "black", bevel=0.0015, corner=0.01)
            for y, z in ((0.364, -0.07), (0.364, 0.0), (0.364, 0.055), (0.412, -0.07), (0.412, -0.02)):
                screw(p, y, z, 0.006, 0.0045)
            p.disc(0.418, 0.03, 0.026, 0.004, 0.013, "molded", bevel=0.003, n=36)
            screw(p, 0.418, 0.03, 0.013, 0.009)
    p.box(-0.045, 0.045, 0.36, 0.41, -0.03, 0.06, "molded", bevel=0.004, corner=0.008)

    # The claw: a wrapped upper beak and a slim lower jaw, with dark ribs between them
    def jaw(keys, mat, e, count=26):
        lo, hi = keys[0][0], keys[-1][0]
        rows = []
        for i in range(count + 1):
            y = lo + (hi - lo) * (1 - (1 - i / count) ** 1.5)
            cz, hw, up, down = spline(keys, y)
            rows.append([(a, y, cz + (bb * up if bb > 0 else bb * down)) for a, bb in oval(hw, 1.0, e)])
        skin(p, rows, mat)
    jaw([(0.395, (0.03, 0.045, 0.045, 0.012)), (0.43, (0.032, 0.05, 0.05, 0.014)), (0.5, (0.026, 0.05, 0.046, 0.012)), (0.58, (0.004, 0.047, 0.034, 0.01)),
         (0.64, (-0.022, 0.041, 0.02, 0.008)), (0.668, (-0.036, 0.034, 0.011, 0.006)), (0.676, (-0.041, 0.024, 0.005, 0.004))], "garnet", 4.2)
    jaw([(0.4, (-0.03, 0.044, 0.008, 0.012)), (0.5, (-0.04, 0.044, 0.007, 0.013)), (0.6, (-0.057, 0.041, 0.006, 0.01)), (0.645, (-0.062, 0.033, 0.005, 0.006)),
         (0.655, (-0.0625, 0.022, 0.003, 0.003))], "garnet", 4.2)
    for k in range(11):
        y = 0.415 + k * 0.019
        cz = spline([(0.41, (0.0,)), (0.5, (-0.004,)), (0.6, (-0.034,)), (0.64, (-0.048,))], y)[0]
        w = 0.036 - 0.0006 * k
        p.box(-w, w, y, y + 0.009, cz - 0.022 + 0.0008 * k, cz + 0.016 - 0.0009 * k, "molded", bevel=0.0015)

    # Thermal camera slung under the claw, with a knurled focus ring and a blue band
    with Turned(p, at(0, 0, -0.092) @ ALONG_Y):
        lathe(p, 0, 0, [(0.034, 0.37, "molded"), (0.0385, 0.374, "molded"), (0.0385, 0.44, "molded"), (0.0425, 0.443, "black"), (0.0425, 0.452, "black"),
                        (0.0445, 0.453, "blue"), (0.0445, 0.459, "blue"), (0.0425, 0.46, "black"), (0.0455, 0.464, "black"), (0.0455, 0.482, "black")], n=60)
        for k in range(44):
            with Turned(p, Matrix.Rotation(2 * math.pi * k / 44, 4, "Z")):
                p.box(0.0445, 0.0472, -0.0016, 0.0016, 0.484, 0.51, "rubber")
        lathe(p, 0, 0, [(0.0452, 0.482, "rubber"), (0.0452, 0.512, "black"), (0.048, 0.515, "black"), (0.0485, 0.536, "black"), (0.047, 0.539, "black"),
                        (0.0445, 0.539, "black"), (0.0425, 0.53, "dark"), (0.0395, 0.522, "dark"), (0.0385, 0.514, "black"), (0.0365, 0.513, "black"),
                        (0.036, 0.508, "lens"), (0.03, 0.5125, "lens"), (0.02, 0.5165, "lens"), (0.01, 0.5185, "lens"), (0.001, 0.519, "lens")], n=60)
    p.box(-0.03, 0.03, 0.372, 0.425, -0.066, -0.03, "black", bevel=0.002, corner=0.004)
    ribbed(p, [(-0.03, 0.375, -0.1), (-0.06, 0.34, -0.1), (-0.07, 0.29, -0.06), (-0.062, 0.25, 0.0)], 0.0055, "cable", 0.007, 0.1)
    finish(p, M, head)

    legs = []
    for sy_ in (1, -1):
        for sx in (1, -1):
            thigh, shin = Part("thigh"), Part("shin")
            # A ribbed carbon shell, full at the hip and slim at the knee
            keys = [(-0.072, (0.0, 0.01, 0.018)), (-0.066, (0.0, 0.024, 0.04)), (-0.045, (0.0, 0.033, 0.057)), (0.0, (0.002, 0.037, 0.066)), (0.06, (0.007, 0.036, 0.06)),
                    (0.14, (0.01, 0.032, 0.049)), (0.22, (0.008, 0.029, 0.042)), (0.29, (0.003, 0.0275, 0.038)), (0.33, (0.001, 0.025, 0.032))]
            rings = []
            for i in range(61):
                d = -0.072 + 0.402 * i / 60
                cy, hw, hd = spline(keys, d)
                rings.append([(a, cy + bb, -d) for a, bb in oval(hw, hd, 2.5, 52)])
            skin(thigh, rings, "ribs")
            for s in (-1, 1):
                with Turned(thigh, FACE_SIDE @ Matrix.Scale(s, 4, (0, 0, 1))):
                    # Motor tucked behind the shell, with its vent slots
                    with Turned(thigh, Matrix.Rotation(0.5, 4, "Z")):
                        thigh.box(-0.082, -0.012, -0.085, -0.005, 0, 0.031, "molded", bevel=0.008, corner=0.016)
                        for k in range(6):
                            thigh.box(-0.074 + k * 0.0098, -0.0695 + k * 0.0098, -0.074, -0.022, 0.0305, 0.0316, "dark", corner=0.002)
                        thigh.box(-0.077, -0.016, -0.08, -0.016, 0.029, 0.031, "black", corner=0.01)
                    # Knee cheeks and their bolts
                    thigh.disc(0, -THIGH, 0.03, 0, 0.0275, "molded", bevel=0.004, n=36)
                    thigh.box(-0.028, 0.026, -THIGH - 0.002, -THIGH + 0.075, 0, 0.0265, "molded", bevel=0.004, corner=0.008)
                    screw(thigh, 0, -THIGH, 0.0275, 0.0095)
                    for k in range(3):
                        thigh.box(-0.02, 0.016, -THIGH + 0.03 + k * 0.012, -THIGH + 0.036 + k * 0.012, 0.0262, 0.0278, "molded", bevel=0.0005)
                    thigh.disc(0, 0, 0.044, 0.03, 0.0405, "molded", bevel=0.004, n=44)
                    for k in range(6):
                        a = math.pi / 3 * k + 0.2
                        screw(thigh, 0.034 * math.cos(a), 0.034 * math.sin(a), 0.0405, 0.0035)
            # Bumper on the front of the knee, scuffed down to the yellow
            rings = [[(a, 0.03 + 0.004 * math.sin(math.pi * u) + bb, -THIGH + 0.022 - 0.05 * u) for a, bb in oval(0.019, 0.006, 3)] for u in (0, 0.2, 0.5, 0.8, 1)]
            skin(thigh, rings, "yellow")

            # Lower leg: a slim molded blade with a channel down each side, flaring at the foot
            keys = [(-0.03, (0.0, 0.013, 0.018)), (0.0, (0.0, 0.0165, 0.028)), (0.05, (-0.003, 0.0155, 0.031)), (0.12, (0.003, 0.013, 0.0255)), (0.2, (0.011, 0.0112, 0.018)),
                    (0.27, (0.01, 0.0112, 0.0165)), (0.32, (0.003, 0.0135, 0.022)), (0.35, (0.0, 0.0145, 0.0255))]
            rings = []
            for i in range(49):
                d = -0.03 + 0.38 * i / 48
                cy, hw, hd = spline(keys, d)
                cut = 0.36 * min(1, max(0, (d - 0.03) / 0.03)) * min(1, max(0, (0.325 - d) / 0.03))
                rings.append([(a * (1 - cut if abs(bb) < 0.56 * hd else 1), cy + bb, -d) for a, bb in oval(hw, hd, 5, 52)])
            skin(shin, rings, "molded")
            with Turned(shin, at(0, 0, -SHIN) @ FACE_SIDE):
                shin.disc(0, 0, 0.029, -0.0195, 0.0195, "rubber", bevel=0.005, n=44)
                for s in (-1, 1):
                    with Turned(shin, Matrix.Scale(s, 4, (0, 0, 1))):
                        shin.disc(0, 0, 0.0185, 0.018, 0.0215, "molded", bevel=0.001, n=32)
                        screw(shin, 0, 0, 0.0215, 0.006)
                for k in range(22):
                    a = 2 * math.pi * k / 22
                    with Turned(shin, Matrix.Rotation(a, 4, "Z")):
                        z = 0.006 if k % 2 else 0.0
                        shin.box(0.027, 0.0325, -0.0027, 0.0027, -0.0175 + z, 0.0115 + z, "rubber", bevel=0.0006)
            for s in (-1, 1):
                with Turned(shin, at(s * 0.0155, -0.003, -0.052) @ FACE_SIDE @ Matrix.Scale(s, 4, (0, 0, 1))):
                    shin.prism([(-0.0095, -0.008), (0.0095, -0.008), (0, 0.0095)], -0.005, 0.0006, "yellow")
                    shin.prism([(-0.0032, -0.0045), (0.0032, -0.0045), (0, 0.0035)], 0.0006, 0.0008, "dark")
            legs.append((sx, sy_, finish(thigh, M, root), finish(shin, M, root)))
    return root, head, legs


# ---------- the drone ----------
def build_drone(M):
    root = empty("drone")
    # Upper shell: flat folded panels with crisp edges, as in the Caelus render
    p = Part("drone_shell")

    def ring8(w, front, back, z):
        return [(w * x, front * y if y > 0 else back * y, z) for x, y in ((1, 0.45), (0.55, 1), (-0.55, 1), (-1, 0.45), (-1, -0.45), (-0.55, -1), (0.55, -1), (1, -0.45))]
    rows = [ring8(0.146, 0.24, 0.205, 0.004), ring8(0.15, 0.247, 0.21, 0.022), ring8(0.077, 0.115, 0.13, 0.083)]
    skin(p, rows, "shell")
    finish(p, M, root, sharp=6, bevel=0.0016)

    p = Part("drone_body")
    # Lower tray, set in slightly so there is a shadow line under the shell
    skin(p, [ring8(0.14, 0.228, 0.196, 0.0045), ring8(0.14, 0.228, 0.196, -0.002), ring8(0.138, 0.224, 0.193, -0.004), ring8(0.115, 0.19, 0.165, -0.036),
             ring8(0.1, 0.165, 0.145, -0.041)], "molded")
    for x, y in ((0.105, 0.0), (-0.105, 0.0), (0.058, 0.185), (-0.058, 0.185), (0.058, -0.16), (-0.058, -0.16)):
        with Turned(p, at(x * 1.27, y * 1.24, 0.0135) @ (Matrix.Rotation(math.atan2(y, x), 4, "Z") @ FACE_SIDE)):
            screw(p, 0, 0, -0.0005, 0.0036)
    # Battery held by a strap, a carbon plate, and the scanner below
    p.box(-0.042, 0.042, -0.13, 0.0, -0.078, -0.04, "black", bevel=0.003, corner=0.006)
    p.box(-0.0435, 0.0435, -0.08, -0.058, -0.0795, -0.038, "rubber", bevel=0.001, corner=0.006)
    p.box(-0.06, 0.06, 0.015, 0.12, -0.0475, -0.0435, "twill", corner=0.008)
    for x in (-0.05, 0.05):
        for y in (0.025, 0.11):
            p.disc(x, y, 0.004, -0.0435, -0.036, "metal", n=16)
            screw(p, x, y, -0.0495, 0.0036)
    sy = 0.0675
    lathe(p, 0, sy, [(0.03, -0.108, "molded"), (0.0345, -0.1065, "molded"), (0.0355, -0.103, "molded"), (0.0355, -0.092, "molded"), (0.0348, -0.0915, "glass"),
                     (0.0348, -0.081, "glass"), (0.0355, -0.0805, "molded"), (0.0355, -0.072, "molded"), (0.031, -0.071, "molded"), (0.031, -0.066, "dark"),
                     (0.039, -0.065, "molded"), (0.0395, -0.048, "molded")], n=52)
    # Forward camera
    with Turned(p, at(0, 0.2, -0.02) @ FACE_FRONT):
        p.box(-0.019, 0.019, -0.013, 0.013, -0.01, 0.022, "black", bevel=0.002, corner=0.004)
        lathe(p, 0, 0, [(0.0095, 0.022, "molded"), (0.0095, 0.03, "molded"), (0.0075, 0.0305, "molded"), (0.0068, 0.028, "lens"), (0.003, 0.0292, "lens"), (0.0005, 0.0294, "lens")], n=28)
    # Position puck on a thin mast, and two antennas
    p.disc(0, -0.105, 0.003, 0.075, 0.116, "twill", n=14)
    lathe(p, 0, -0.105, [(0.01, 0.115, "molded"), (0.0165, 0.1165, "molded"), (0.017, 0.123, "molded"), (0.0135, 0.126, "molded")], n=36)
    for s in (-1, 1):
        p.tube([(s * 0.05, -0.185, -0.01), (s * 0.075, -0.235, 0.012), (s * 0.095, -0.275, 0.04)], 0.0022, "rubber", n=10)
        p.tube([(s * 0.0895, -0.264, 0.0325), (s * 0.095, -0.275, 0.04), (s * 0.106, -0.297, 0.056)], 0.0042, "rubber", n=12)

    props = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            hx, hy = sx * 0.33, sy * 0.33
            turn = math.atan2(hy, hx)
            reach = math.hypot(hx, hy)
            out = Matrix.Rotation(turn, 4, "Z")
            with Turned(p, out):
                # Woven carbon tube in a bolted clamp, with the motor wires along it
                with Turned(p, FACE_SIDE):
                    p.disc(0, -0.012, 0.0125, 0.09, reach - 0.02, "twill", n=36)
                p.box(0.1, 0.172, -0.021, 0.021, -0.033, 0.0, "molded", bevel=0.003, corner=0.005)
                for x in (0.142, 0.162):
                    for y in (-0.0165, 0.0165):
                        screw(p, x, y, 0.0, 0.0032)
                for k, (dy, mat) in enumerate(((-0.004, "red_wire"), (0.0, "cable"), (0.004, "cable"))):
                    p.tube([(0.165, dy, -0.027), (0.25, dy * 1.2, -0.0265), (0.36, dy, -0.027), (reach - 0.045, dy * 1.5, -0.024), (reach - 0.024, dy * 2, -0.004)], 0.0016, mat, n=8)
                for x in (0.23, 0.33):
                    with Turned(p, at(x, 0, -0.0145) @ FACE_SIDE):
                        p.disc(0, 0, 0.0155, 0, 0.0035, "rubber", n=28)
                # Motor plate and the open cage under it
                p.hull(reach - 0.052, 0.013, reach, 0.024, 0.0, 0.0035, "twill")
                p.hull(reach - 0.052, 0.013, reach, 0.02, -0.0275, -0.0245, "twill")
                for a in (0.7, 2.2, 3.9, 5.4):
                    p.disc(reach + 0.0165 * math.cos(a), 0.0165 * math.sin(a), 0.0026, -0.0245, 0.0, "metal", n=12)
                    screw(p, reach + 0.0165 * math.cos(a), 0.0165 * math.sin(a), 0.0035, 0.0024)
                p.box(reach + 0.019, reach + 0.0205, -0.0028, 0.0028, -0.019, -0.0155, "red" if sy < 0 else "white", corner=0.001)
            # Motor: copper windings showing between the base and the spinning bell
            lathe(p, hx, hy, [(0.016, 0.0035, "molded"), (0.0185, 0.005, "molded"), (0.0185, 0.0085, "molded"), (0.013, 0.009, "dark"), (0.013, 0.013, "dark")], n=36)
            for k in range(12):
                with Turned(p, at(hx, hy, 0) @ Matrix.Rotation(math.pi / 6 * k, 4, "Z")):
                    p.box(0.0105, 0.0168, -0.0028, 0.0028, 0.0085, 0.0135, "copper", bevel=0.001)
            # Leg: a thin carbon rod with a rubber foot
            foot = Vector((hx * 0.86, hy * 0.86, -0.2))
            p.tube([(hx * 0.68, hy * 0.68, -0.018), foot], 0.0046, "twill", n=16)
            p.tube([foot + Vector((0, 0, 0.016)), foot + Vector((0, 0, -0.004))], 0.0072, "rubber", n=16)
            p.box(hx * 0.68 - 0.012, hx * 0.68 + 0.012, hy * 0.68 - 0.012, hy * 0.68 + 0.012, -0.032, 0.003, "molded", bevel=0.002, corner=0.004)

            q = Part("prop")
            lathe(q, 0, 0, [(0.0175, 0.0138, "black"), (0.0192, 0.0145, "black"), (0.0192, 0.029, "black"), (0.0175, 0.032, "metal"), (0.008, 0.0335, "metal"),
                            (0.0045, 0.034, "metal"), (0.0045, 0.05, "metal")], n=36)
            for k in range(9):
                with Turned(q, Matrix.Rotation(2 * math.pi * k / 9, 4, "Z")):
                    q.box(0.0186, 0.0194, -0.002, 0.002, 0.016, 0.027, "metal")
            lathe(q, 0, 0, [(0.0095, 0.0345, "prop"), (0.011, 0.0355, "prop"), (0.011, 0.043, "prop"), (0.0095, 0.044, "prop")], n=30)
            lathe(q, 0, 0, [(0.0062, 0.044, "metal"), (0.0065, 0.0445, "metal"), (0.0065, 0.0495, "metal"), (0.004, 0.0525, "metal")], n=6)
            way = sx * sy
            for k in range(3):
                rows = []
                for i in range(15):
                    u = i / 14
                    r = 0.008 + 0.17 * u
                    chord, twist, thick, sweep = spline([(0, (0.013, 0.55, 0.0045, 0)), (0.18, (0.028, 0.5, 0.0028, 0.001)), (0.45, (0.036, 0.32, 0.0019, 0.002)),
                                                         (0.8, (0.027, 0.2, 0.0013, -0.002)), (0.96, (0.014, 0.16, 0.001, -0.007)), (1, (0.004, 0.15, 0.0006, -0.011))], u)
                    c, s = math.cos(twist), math.sin(twist) * way
                    rows.append([(r, sweep * way + a * c - bb * s, 0.0393 + a * s + bb * c + 0.006 * u * u) for a, bb in oval(chord / 2, thick / 2, 2.0, 20)])
                with Turned(q, Matrix.Rotation(2 * math.pi * k / 3, 4, "Z")):
                    skin(q, rows, "prop")
            props.append((finish(q, M, root, bevel=0.0), hx, hy, way))
    finish(p, M, root, bevel=0.0008)
    return root, props
