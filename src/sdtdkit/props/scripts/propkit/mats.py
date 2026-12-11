"""Procedural, worn materials for block models (Cycles nodes, baked to textures later).

Every material is the same layer stack: a base (flat colour, printed artwork, wood grain or a
dead CRT), then scratches, chipped edges down to what is underneath, rust, grime in the
crevices, drip streaks, dust on what faces up and dirt near the floor. The masks come from the
shape itself (bevel and occlusion lookups) and from noise in object space, so wear crosses UV
seams and lines up between parts.
"""
import os
import zlib

import bpy

DUST = (0.36, 0.31, 0.25)
GRIME = (0.10, 0.075, 0.05)
FLOOR_DIRT = (0.17, 0.13, 0.095)
BOARD_A = (0.50, 0.36, 0.21)
BOARD_B = (0.27, 0.18, 0.10)
STEEL = (0.46, 0.46, 0.47)
RUST_A = (0.21, 0.075, 0.025)
RUST_B = (0.40, 0.17, 0.06)

PRESETS = {
    # painted or laminated particle board (cabinet bodies)
    "laminate": dict(rough=0.5, under="board", chips=0.55, scratch=0.45, dust=0.6, grime=0.7, bump="peel", bevel=0.003),
    # vinyl artwork stuck on a cabinet side
    "print": dict(rough=0.42, under="board", chips=0.5, peel=0.5, scratch=0.7, scratch_color=(0.62, 0.6, 0.55), dust=0.6, grime=0.7,
                  fade=0.5, bump="peel", bevel=0.003),
    # artwork behind plexiglass (marquees, bezels, backglasses)
    "plexi": dict(rough=0.1, under=(0.05, 0.05, 0.05), chips=0.0, scratch=0.55, scratch_color=(0.5, 0.5, 0.5), dust=0.75,
                  grime=0.6, fade=0.3, bump="none", bevel=0.002),
    # powder-coated steel (coin doors, frames)
    "paint_metal": dict(rough=0.55, under="steel", chips=0.5, scratch=0.5, rust=0.55, dust=0.6, grime=0.7, bump="wrinkle", bevel=0.002),
    "metal": dict(color=(0.5, 0.5, 0.52), rough=0.3, metal=1.0, under="steel", chips=0.0, scratch=0.6, rust=0.3, dust=0.6,
                  grime=0.7, bump="brushed", bevel=0.002),
    "chrome": dict(color=(0.75, 0.75, 0.76), rough=0.14, metal=1.0, under="steel", chips=0.0, scratch=0.45, rust=0.22, dust=0.55,
                   grime=0.6, bump="none", bevel=0.002),
    "plastic": dict(rough=0.3, under=None, chips=0.0, scratch=0.65, dust=0.55, grime=0.75, bump="none", bevel=0.002),
    "rubber": dict(color=(0.02, 0.02, 0.02), rough=0.85, under=None, chips=0.0, scratch=0.3, dust=0.7, grime=0.5, bump="peel", bevel=0.003),
    "vinyl": dict(rough=0.55, under=(0.62, 0.5, 0.24), chips=0.45, scratch=0.5, dust=0.6, grime=0.8, bump="peel", bevel=0.01),
    "felt": dict(rough=0.95, under=(0.2, 0.17, 0.13), chips=0.15, scratch=0.0, dust=0.7, grime=0.9, bump="fuzz", bevel=0.002),
    "wood": dict(base="wood", wood=((0.50, 0.33, 0.16), (0.30, 0.17, 0.07)), grain="y", rough=0.38, under=(0.55, 0.42, 0.26),
                 chips=0.3, scratch=0.7, scratch_color=(0.6, 0.48, 0.3), dust=0.6, grime=0.7, bump="grain", bevel=0.003),
    "screen": dict(base="screen", rough=0.07, under=None, chips=0.0, scratch=0.25, scratch_color=(0.3, 0.3, 0.3), dust=0.9,
                   grime=0.5, bump="none", bevel=0.004),
}


class G:
    """Small helper for wiring shader nodes."""

    def __init__(self, mat):
        self.nt = mat.node_tree

    def new(self, kind, **props):
        node = self.nt.nodes.new(kind)
        for k, v in props.items():
            setattr(node, k, v)
        return node

    def put(self, sock, v):
        if v is None:
            return
        if isinstance(v, bpy.types.NodeSocket):
            self.nt.links.new(v, sock)
        elif isinstance(v, (int, float)):
            sock.default_value = v if sock.type == "VALUE" else ((v, v, v, 1.0) if sock.type == "RGBA" else (v, v, v))
        else:
            v = tuple(v)
            sock.default_value = (*v, 1.0) if sock.type == "RGBA" and len(v) == 3 else v

    @staticmethod
    def by_id(sockets, ident):
        for s in sockets:
            if s.identifier == ident:
                return s
        raise KeyError(ident)

    def math(self, op, a, b=None, clamp=False):
        n = self.new("ShaderNodeMath", operation=op, use_clamp=clamp)
        self.put(n.inputs[0], a)
        self.put(n.inputs[1], b)
        return n.outputs[0]

    def add(self, a, b):
        return self.math("ADD", a, b)

    def sub(self, a, b):
        return self.math("SUBTRACT", a, b)

    def mul(self, a, b):
        return self.math("MULTIPLY", a, b)

    def sat(self, a):
        return self.math("ADD", a, 0.0, clamp=True)

    def vmax(self, a, b):
        return self.math("MAXIMUM", a, b)

    def smooth(self, x, lo, hi):
        """0 at lo, 1 at hi, smooth between, clamped. lo may be above hi."""
        n = self.new("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP")
        if lo > hi:
            self.put(n.inputs["From Min"], hi)
            self.put(n.inputs["From Max"], lo)
            self.put(n.inputs["To Min"], 1.0)
            self.put(n.inputs["To Max"], 0.0)
        else:
            self.put(n.inputs["From Min"], lo)
            self.put(n.inputs["From Max"], hi)
        self.put(n.inputs["Value"], x)
        return n.outputs[0]

    def mix(self, fac, a, b):
        n = self.new("ShaderNodeMix", data_type="RGBA", clamp_factor=True)
        self.put(self.by_id(n.inputs, "Factor_Float"), fac)
        self.put(self.by_id(n.inputs, "A_Color"), a)
        self.put(self.by_id(n.inputs, "B_Color"), b)
        return self.by_id(n.outputs, "Result_Color")

    def mixf(self, fac, a, b):
        n = self.new("ShaderNodeMix", data_type="FLOAT", clamp_factor=True)
        self.put(self.by_id(n.inputs, "Factor_Float"), fac)
        self.put(self.by_id(n.inputs, "A_Float"), a)
        self.put(self.by_id(n.inputs, "B_Float"), b)
        return self.by_id(n.outputs, "Result_Float")

    def tint(self, color, by, fac):
        """Multiply colour by `by`, weighted by fac."""
        n = self.new("ShaderNodeMix", data_type="RGBA", blend_type="MULTIPLY", clamp_factor=True)
        self.put(self.by_id(n.inputs, "Factor_Float"), fac)
        self.put(self.by_id(n.inputs, "A_Color"), color)
        self.put(self.by_id(n.inputs, "B_Color"), by)
        return self.by_id(n.outputs, "Result_Color")

    def vmap(self, vec, loc=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1)):
        n = self.new("ShaderNodeMapping")
        self.put(n.inputs["Vector"], vec)
        n.inputs["Location"].default_value = loc
        n.inputs["Rotation"].default_value = rot
        n.inputs["Scale"].default_value = scale
        return n.outputs[0]

    def noise(self, vec, scale, detail=3.0, rough=0.5):
        n = self.new("ShaderNodeTexNoise")
        self.put(n.inputs["Vector"], vec)
        self.put(n.inputs["Scale"], scale)
        self.put(n.inputs["Detail"], detail)
        self.put(n.inputs["Roughness"], rough)
        return n.outputs[0]

    def dot(self, a, b):
        n = self.new("ShaderNodeVectorMath", operation="DOT_PRODUCT")
        self.put(n.inputs[0], a)
        self.put(n.inputs[1], b)
        return n.outputs["Value"]

    def xyz(self, vec):
        n = self.new("ShaderNodeSeparateXYZ")
        self.put(n.inputs[0], vec)
        return n.outputs

    def lines(self, vec, normal, scale=9.0, width=0.02, angles=(0.15, 1.25)):
        """Long thin scratches lying in the surface: borders of stretched 2D Voronoi cells,
        projected along whichever axis the face looks down."""
        x, y, z = self.xyz(vec)
        nx, ny, nz = (self.math("ABSOLUTE", c) for c in self.xyz(normal))
        total = None
        for (u, v), w in (((y, z), nx), ((x, z), ny), ((x, y), nz)):
            c = self.new("ShaderNodeCombineXYZ")
            self.put(c.inputs[0], u)
            self.put(c.inputs[1], v)
            plane = None
            for k, ang in enumerate(angles):
                m = self.vmap(c.outputs[0], loc=(k * 7.3, k * 3.1, 0), rot=(0, 0, ang), scale=(scale * 0.03, scale, 1))
                n = self.new("ShaderNodeTexVoronoi", voronoi_dimensions="2D", feature="DISTANCE_TO_EDGE")
                self.put(n.inputs["Vector"], m)
                self.put(n.inputs["Scale"], 1.0)
                ln = self.smooth(n.outputs["Distance"], width, width * 0.3)
                plane = ln if plane is None else self.vmax(plane, ln)
            plane = self.mul(plane, self.smooth(w, 0.5, 0.75))
            total = plane if total is None else self.vmax(total, plane)
        return total


def _image(name, art_dir):
    """Load a panel image. The artwork is kept as JPEG, the drawn extras as PNG."""
    path = name if os.path.isabs(name) else os.path.join(art_dir, name)
    if not os.path.exists(path):
        alt = os.path.splitext(path)[0] + (".jpg" if path.endswith(".png") else ".png")
        if not os.path.exists(alt):
            raise FileNotFoundError(path)
        path = alt
    return bpy.data.images.load(path, check_existing=True)


def _seed(text):
    h = zlib.crc32(text.encode())
    return ((h & 0xFF) * 0.37, ((h >> 8) & 0xFF) * 0.37, ((h >> 16) & 0xFF) * 0.37)


def make(key, spec, machine, wear=1.0, art_dir=None):
    """Build the material for one slot. Returns the bpy material."""
    p = dict(color=(0.5, 0.5, 0.5), rough=0.5, metal=0.0, under=None, chips=0.0, scratch=0.0, scratch_color=None,
             dust=0.5, grime=0.5, rust=0.0, fade=0.0, streaks=0.6, bump="none", bevel=0.003, base="color",
             edge_width=0.03, wear=1.0, wrap=False)
    p.update(PRESETS[spec.get("kind", "laminate")])
    p.update(spec)
    w = wear * p["wear"]

    mat = bpy.data.materials.new(f"{machine}_{key}")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    g = G(mat)

    tc = g.new("ShaderNodeTexCoord")
    obj_p = tc.outputs["Object"]
    ms = _seed(machine)
    ks = _seed(machine + key)
    P = g.vmap(obj_p, loc=ms)  # shared by the whole machine: dust, grime, streaks
    Pm = g.vmap(obj_p, loc=ks)  # this material only: chips, scratches
    geo = g.new("ShaderNodeNewGeometry")
    N = geo.outputs["Normal"]
    nz = g.xyz(N)[2]
    pz = g.xyz(obj_p)[2]

    bev = g.new("ShaderNodeBevel", samples=6)
    bev.inputs["Radius"].default_value = p["bevel"]
    wide = g.new("ShaderNodeBevel", samples=6)
    wide.inputs["Radius"].default_value = p["edge_width"]
    edge = g.sat(g.mul(g.sub(1.0, g.dot(wide.outputs[0], N)), 4.0))
    ao = g.new("ShaderNodeAmbientOcclusion", samples=8)
    ao.inputs["Distance"].default_value = 0.22
    crev = g.smooth(g.sub(1.0, ao.outputs["AO"]), 0.12, 0.6)

    nb = g.noise(P, 2.6, 4, 0.6)
    nb2 = g.noise(P, 1.3, 3, 0.55)
    nm = g.noise(Pm, 13.0, 5, 0.55)
    nh = g.noise(Pm, 24.0, 2, 0.5)
    nf = g.noise(Pm, 120.0, 2, 0.5)
    floor = g.mul(g.smooth(pz, 0.42, 0.02), g.add(0.35, g.mul(nm, 0.9)))

    # ---- base ----------------------------------------------------------------------
    rough = p["rough"]
    metal = p["metal"]
    if "image" in p:
        uv = g.new("ShaderNodeUVMap", uv_map="art")
        # wrap: the art tiles past its edges (a reel strip goes round); otherwise its edge rows extend
        img = g.new("ShaderNodeTexImage", extension="REPEAT" if p["wrap"] else "EXTEND")
        img.image = _image(p["image"], art_dir)
        g.put(img.inputs["Vector"], uv.outputs[0])
        color = img.outputs["Color"]
        if p["fade"] > 0:
            f = p["fade"] * min(w, 1.5)
            hsv = g.new("ShaderNodeHueSaturation")
            g.put(hsv.inputs["Saturation"], g.sub(1.0, g.mul(g.add(0.3, g.mul(nb2, 0.7)), f * 0.5)))
            g.put(hsv.inputs["Value"], 1.0)
            g.put(hsv.inputs["Color"], color)
            color = g.mix(g.mul(g.add(0.25, nb), f * 0.16), hsv.outputs[0], (0.6, 0.56, 0.48))
    elif p["base"] == "wood":
        a, b = p["wood"]
        st = {"x": (1.2, 30, 30), "y": (30, 1.2, 30), "z": (30, 30, 1.2)}[p["grain"]]
        gr = g.noise(g.vmap(Pm, scale=st), 1.0, 6, 0.65)
        gr2 = g.noise(g.vmap(Pm, scale=tuple(s * 4 for s in st)), 1.0, 2, 0.5)
        color = g.mix(g.smooth(g.add(g.mul(gr, 0.8), g.mul(gr2, 0.2)), 0.35, 0.65), a, b)
    elif p["base"] == "screen":
        # a dead CRT: near-black grey-green glass, a touch lighter toward the middle
        color = g.mix(g.mul(nb2, 0.6), (0.022, 0.026, 0.024), (0.045, 0.052, 0.048))
        if "burn" in p:
            uv = g.new("ShaderNodeUVMap", uv_map="art")
            img = g.new("ShaderNodeTexImage", extension="EXTEND")
            img.image = _image(p["burn"], art_dir)
            g.put(img.inputs["Vector"], uv.outputs[0])
            bw = g.new("ShaderNodeRGBToBW")
            g.put(bw.inputs[0], img.outputs["Color"])
            color = g.mix(g.mul(bw.outputs[0], 0.07), color, (0.35, 0.42, 0.36))
    else:
        c = p["color"]
        # slight uneven tone so flat colours don't look computer-perfect
        color = g.mix(g.mul(nb, 0.22), c, tuple(x * 0.72 for x in c))

    height = g.mul(nf, 0.0)
    if p["bump"] == "peel":
        height = g.mul(nf, 0.12)
    elif p["bump"] == "wrinkle":
        height = g.mul(g.noise(Pm, 420.0, 1, 0.5), 0.5)
    elif p["bump"] == "brushed":
        height = g.mul(g.noise(g.vmap(Pm, scale=(6, 400, 400)), 1.0, 2, 0.5), 0.18)
    elif p["bump"] == "grain":
        st = {"x": (2, 60, 60), "y": (60, 2, 60), "z": (60, 60, 2)}[p.get("grain", "y")]
        height = g.mul(g.noise(g.vmap(Pm, scale=st), 1.0, 3, 0.6), 0.25)
    elif p["bump"] == "fuzz":
        height = g.mul(g.noise(Pm, 600.0, 1, 0.5), 0.5)

    # ---- scratches -----------------------------------------------------------------
    if p["scratch"] > 0:
        s = p["scratch"] * w
        ln = g.vmax(g.lines(Pm, N, 9.0, 0.03), g.mul(g.lines(Pm, N, 21.0, 0.03, angles=(0.6, 2.2)), 0.55))
        lo = 0.64 - 0.12 * min(s, 1.5)
        patch = g.smooth(g.add(nb, g.mul(floor, 0.08)), lo, lo + 0.12)
        scr = g.mul(ln, patch)
        # scuffed haze where things rubbed
        haze = g.mul(g.smooth(g.mul(nb, nm), 0.33, 0.43), 0.3 * min(s, 1.0))
        sc = p["scratch_color"]
        if sc is None:
            c = p["color"] if "image" not in p and p["base"] == "color" else (0.5, 0.5, 0.5)
            sc = tuple(min(1.0, x * 1.4 + 0.05) for x in c)
        color = g.mix(g.mul(scr, 0.8), color, sc)
        if p["metal"] < 0.5:
            color = g.mix(g.mul(haze, 0.3), color, sc)
        rough = g.mixf(g.sat(g.add(g.mul(scr, 0.9), haze)), rough, max(0.55, p["rough"]))
        height = g.sub(height, g.mul(scr, 0.6))

    # ---- prints coming away in patches ---------------------------------------------------
    if p.get("peel", 0) > 0 and p["under"] is not None:
        pl = p["peel"] * w
        th = 0.76 - 0.12 * min(pl, 1.6)
        peel = g.smooth(g.add(g.add(g.mul(nb, 0.8), g.mul(nm, 0.2)), g.add(g.mul(edge, 0.22), g.mul(floor, 0.3))), th, th + 0.025)
        backing = p.get("backing", (0.16, 0.12, 0.08))
        color = g.mix(peel, color, g.mix(g.mul(nm, 0.5), backing, tuple(min(1, x * 1.8 + 0.02) for x in backing)))
        rough = g.mixf(peel, rough, 0.7)
        height = g.sub(height, g.mul(peel, 0.9))

    # ---- chips down to what's underneath ----------------------------------------------
    if p["chips"] > 0 and p["under"] is not None:
        c = p["chips"] * w
        et = g.mul(g.add(edge, g.mul(floor, 0.35)), g.add(0.25, g.mul(nm, 1.5)))
        chip = g.smooth(g.mul(et, 1.0 + c), 0.6, 0.7)
        ding = g.mul(g.smooth(nh, 0.76 - 0.07 * min(c, 1.5), 0.78 - 0.07 * min(c, 1.5)), g.smooth(nb, 0.4, 0.6))
        chip = g.vmax(chip, ding)
        if p["under"] == "board":
            ucol, urough, umetal = g.mix(nf, BOARD_A, BOARD_B), 0.92, 0.0
        elif p["under"] == "steel":
            ucol, urough, umetal = g.mix(g.mul(nm, 0.5), STEEL, tuple(x * 0.6 for x in STEEL)), 0.42, 1.0
        else:
            ucol, urough, umetal = p["under"], 0.85, 0.0
        color = g.mix(chip, color, ucol)
        rough = g.mixf(chip, rough, urough)
        metal = g.mixf(chip, metal, umetal)
        height = g.sub(height, g.mul(chip, 1.6))
    else:
        chip = None

    # ---- rust ----------------------------------------------------------------------
    if p["rust"] > 0:
        r = p["rust"] * w
        field = g.add(g.add(g.mul(nb, 0.55), g.mul(nm, 0.45)), g.add(g.mul(crev, 0.25), g.mul(floor, 0.25)))
        if chip is not None:
            field = g.add(field, g.mul(chip, 0.3))
        else:
            field = g.add(field, g.mul(edge, 0.12))
        lo = 0.86 - 0.22 * min(r, 1.6)
        rust = g.smooth(field, lo, lo + 0.1)
        color = g.mix(rust, color, g.mix(nm, RUST_A, RUST_B))
        rough = g.mixf(rust, rough, 0.9)
        metal = g.mixf(rust, metal, 0.0)
        height = g.add(height, g.mul(rust, g.mul(nf, 1.2)))

    # ---- grime, streaks, dust, floor dirt ---------------------------------------------
    gr = p["grime"] * w
    streak = g.mul(g.smooth(g.noise(g.vmap(P, scale=(34, 34, 1.4)), 1.0, 2, 0.5), 0.6, 0.78),
                   g.mul(g.sub(1.0, g.math("ABSOLUTE", nz)), g.smooth(nb2, 0.4, 0.62)))
    grime = g.sat(g.mul(g.add(g.add(g.mul(crev, g.add(0.5, nm)), g.mul(streak, 0.7 * p["streaks"])),
                              g.mul(g.smooth(g.add(g.mul(nb2, 0.6), g.mul(nb, 0.4)), 0.5, 0.66), 0.4)), gr))
    color = g.tint(color, GRIME, g.mul(grime, 0.85))
    rough = g.mixf(grime, rough, 0.88)

    du = p["dust"] * w
    up = g.smooth(nz, 0.25, 0.9)
    dust = g.sat(g.mul(g.add(g.add(g.mul(up, g.add(0.18, g.smooth(g.add(g.mul(nb, 0.7), g.mul(nm, 0.3)), 0.38, 0.7))), g.mul(nm, 0.09)), g.mul(crev, 0.3)), du))
    color = g.mix(g.mul(dust, 0.62), color, DUST)
    rough = g.mixf(dust, rough, 0.95)
    metal = g.mixf(g.sat(g.add(dust, grime)), metal, g.mul(metal, 0.25)) if not isinstance(metal, (int, float)) or metal > 0 else metal
    color = g.mix(g.mul(floor, 0.7 * min(w, 1.5)), color, FLOOR_DIRT)
    rough = g.mixf(g.mul(floor, 0.6), rough, 0.92)

    # ---- outputs ---------------------------------------------------------------------
    bump = g.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.55
    bump.inputs["Distance"].default_value = 0.0006
    g.put(bump.inputs["Height"], height)
    g.put(bump.inputs["Normal"], bev.outputs[0])

    bsdf = g.new("ShaderNodeBsdfPrincipled", name="PK_bsdf")
    out = g.new("ShaderNodeOutputMaterial", name="PK_out")
    for name, val, sock in (("color", color, "Base Color"), ("rough", rough, "Roughness"), ("metal", metal, "Metallic")):
        if name == "color":
            rr = g.new("NodeReroute", name=f"PK_{name}")
            g.put(rr.inputs[0], val)
        else:
            # a value node keeps plain numbers bakeable the same way as wired ones
            rr = g.new("ShaderNodeMath", name=f"PK_{name}", operation="ADD")
            g.put(rr.inputs[0], val)
            rr.inputs[1].default_value = 0.0
        g.put(bsdf.inputs[sock], rr.outputs[0])
    g.put(bsdf.inputs["Normal"], bump.outputs[0])
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    return mat
