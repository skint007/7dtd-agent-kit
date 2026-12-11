"""Geometry builder for block models.

Blender space, metres (one block is one metre). The model's origin is the centre of its block
footprint on the floor. The front faces -Y, +Z is up, +X is to the right of a player standing in
front. With `Place TowardsPlacerInverted` in blocks.xml the front then faces whoever places it.

Faces are counter-clockwise seen from outside: the game draws one side only, so a face wound the
wrong way is invisible from where players stand (run `7dtd-kit props scan` after changing a model).

Every primitive gets its own vertices, so hard edges need no sharp marks and each flat face
unwraps as one island. Curved primitives (lathe, tube, rbox) share vertices and shade smooth.
"""
import math
from contextlib import contextmanager

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


class Builder:
    def __init__(self, name):
        self.name = name
        self.bm = bmesh.new()
        self.uv_art = self.bm.loops.layers.uv.new("art")
        self.texel = self.bm.faces.layers.float.new("texel")
        self.specs = {}  # material key -> spec dict (see mats.py)
        self.slots = []  # material keys in slot order
        self.stack = [Matrix.Identity(4)]
        self.colliders = []  # (lo, hi) boxes; a single box also gives the block its bounds
        self.block = {}  # dim, title, wear, texture (colour map size), icon (az, el)

    # ---- materials -------------------------------------------------------------------
    def material(self, key, **spec):
        self.specs[key] = spec
        return key

    def slot(self, key):
        if key not in self.specs:
            raise KeyError(f"material '{key}' is not defined on {self.name}")
        if key not in self.slots:
            self.slots.append(key)
        return self.slots.index(key)

    # ---- transforms ------------------------------------------------------------------
    @contextmanager
    def at(self, loc=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1)):
        """Nested local frame. rot is XYZ Euler in degrees."""
        m = Matrix.Translation(Vector(loc)) @ Euler([math.radians(a) for a in rot], "XYZ").to_matrix().to_4x4()
        m = m @ Matrix.Diagonal(Vector((*scale, 1.0)))
        self.stack.append(self.stack[-1] @ m)
        try:
            yield
        finally:
            self.stack.pop()

    @contextmanager
    def surface(self, a, b, x=0.0):
        """Local frame lying on a panel that runs from a to b, both (y, z) points of a side
        outline: x across the machine, y along the panel from a toward b, z straight out of it.
        Walk the outline front-bottom, up the front, over the top, down the back. Yields the
        panel's length."""
        dy, dz = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dy, dz)
        dy, dz = dy / length, dz / length
        m = Matrix(((1, 0, 0, x), (0, dy, -dz, a[0]), (0, dz, dy, a[1]), (0, 0, 0, 1)))
        self.stack.append(self.stack[-1] @ m)
        try:
            yield length
        finally:
            self.stack.pop()

    def _flipped(self):
        return self.stack[-1].to_3x3().determinant() < 0

    def _p(self, v):
        return self.stack[-1] @ Vector(v)

    # ---- faces -----------------------------------------------------------------------
    def face(self, pts, mat, art=None, smooth=False, texel=1.0):
        """One polygon, counter-clockwise seen from outside. art: one (u, v) per point."""
        pts = list(pts)
        art = list(art) if art else None
        if self._flipped():
            pts.reverse()
            if art:
                art.reverse()
        verts = [self.bm.verts.new(self._p(p)) for p in pts]
        f = self.bm.faces.new(verts)
        f.material_index = self.slot(mat)
        f.smooth = smooth
        f[self.texel] = texel
        if art:
            for loop, uv in zip(f.loops, art):
                loop[self.uv_art].uv = uv
        return f

    def quad(self, bl, br, tr, tl, mat, art=None, texel=1.0):
        """Corners as seen from outside. art: (u0, v0, u1, v1) or True for the whole image."""
        uv = None
        if art is not None:
            u0, v0, u1, v1 = (0, 0, 1, 1) if art is True else art
            uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        return self.face([bl, br, tr, tl], mat, uv, texel=texel)

    def box(self, lo, hi, mat, skip="", mats=None, art=None, texel=1.0, texels=None):
        """Axis-aligned box. Faces: F front (-y), B back, L (-x), R (+x), T top, D bottom.
        skip: letters of faces to leave out. mats / art / texels: per-face overrides by letter."""
        x0, y0, z0 = lo
        x1, y1, z1 = hi
        mats = mats or {}
        art = art or {}
        texels = texels or {}
        corners = {
            "F": ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)),
            "B": ((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)),
            "R": ((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)),
            "L": ((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)),
            "T": ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)),
            "D": ((x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (x0, y0, z0)),
        }
        for k, c in corners.items():
            if k in skip:
                continue
            self.quad(*c, mats.get(k, mat), art.get(k), texel=texels.get(k, texel))

    def extrude(self, profile, x0, x1, mat, cap_mat=None, cap_art=False, skip_edges=(), edge_mats=None,
                caps="LR", texel=1.0, cap_texel=None, art_box=None):
        """Extrude a (y, z) outline along x. The outline is counter-clockwise seen from +x.
        Edge i runs from point i to i+1. cap_art maps the art image over the outline's bounding
        box (or art_box = (y0, z0, y1, z1)), readable from outside on both sides."""
        cap_mat = cap_mat or mat
        edge_mats = edge_mats or {}
        cap_texel = texel if cap_texel is None else cap_texel
        ys = [p[0] for p in profile]
        zs = [p[1] for p in profile]
        by0, bz0, by1, bz1 = art_box or (min(ys), min(zs), max(ys), max(zs))

        def uv(p, mirror):
            u = (p[0] - by0) / (by1 - by0)
            return (1 - u if mirror else u, (p[1] - bz0) / (bz1 - bz0))

        if "R" in caps:
            self.face([(x1, y, z) for y, z in profile], cap_mat,
                      [uv(p, False) for p in profile] if cap_art else None, texel=cap_texel)
        if "L" in caps:
            rev = list(reversed(profile))
            self.face([(x0, y, z) for y, z in rev], cap_mat,
                      [uv(p, True) for p in rev] if cap_art else None, texel=cap_texel)
        n = len(profile)
        for i in range(n):
            if i in skip_edges:
                continue
            a, b = profile[i], profile[(i + 1) % n]
            self.face([(x0, *a), (x0, *b), (x1, *b), (x1, *a)], edge_mats.get(i, mat), texel=texel)

    # ---- curved primitives -----------------------------------------------------------
    def lathe(self, profile, mat, segs=16, sweep=360.0, texel=1.0, hard=40.0):
        """Revolve (r, z) points about the local z axis. Give the points bottom to top for an
        outward-facing surface. Corners sharper than `hard` degrees get a hard edge."""
        full = abs(sweep - 360.0) < 1e-6
        steps = segs if full else segs + 1
        angs = [math.radians(sweep) * j / segs for j in range(steps)]
        flip = self._flipped()
        slot = self.slot(mat)

        def ring(r, z):
            if r < 1e-9:
                return [self.bm.verts.new(self._p((0, 0, z)))]
            return [self.bm.verts.new(self._p((r * math.cos(a), r * math.sin(a), z))) for a in angs]

        prev_top, prev_dir = None, None
        for i in range(len(profile) - 1):
            (r0, z0), (r1, z1) = profile[i], profile[i + 1]
            d = Vector((r1 - r0, z1 - z0))
            if d.length < 1e-9:
                continue
            d.normalize()
            smooth_join = prev_dir is not None and math.degrees(prev_dir.angle(d)) < hard
            bot = prev_top if smooth_join else ring(r0, z0)
            top = ring(r1, z1)
            count = segs
            for j in range(count):
                j2 = (j + 1) % steps if full else j + 1
                if len(bot) == 1 and len(top) == 1:
                    continue
                if len(bot) == 1:
                    vs = [bot[0], top[j2], top[j]]
                elif len(top) == 1:
                    vs = [bot[j], bot[j2], top[0]]
                else:
                    vs = [bot[j], bot[j2], top[j2], top[j]]
                if flip:
                    vs.reverse()
                try:
                    f = self.bm.faces.new(vs)
                except ValueError:
                    continue
                f.material_index = slot
                f.smooth = True
                f[self.texel] = texel
            prev_top, prev_dir = top, d

    def cyl(self, r, h, mat, segs=16, caps="TD", r_top=None, texel=1.0):
        """Cylinder (or cone frustum) standing on the local origin, along +z."""
        r_top = r if r_top is None else r_top
        prof = []
        if "D" in caps:
            prof.append((0, 0))
        prof += [(r, 0), (r_top, h)]
        if "T" in caps:
            prof.append((0, h))
        self.lathe(prof, mat, segs, texel=texel)

    def sphere(self, r, mat, segs=12, rings=8, squash=1.0, texel=1.0):
        prof = [(r * math.sin(math.pi * i / rings), -r * squash * math.cos(math.pi * i / rings)) for i in range(rings + 1)]
        prof[0] = (0, -r * squash)
        prof[-1] = (0, r * squash)
        self.lathe(prof, mat, segs, texel=texel, hard=180)

    def tube(self, pts, r, mat, segs=8, closed=False, caps=True, texel=1.0):
        """Round bar along a polyline (local space)."""
        pts = [Vector(p) for p in pts]
        n = len(pts)
        flip = self._flipped()
        slot = self.slot(mat)
        tangents = []
        for i in range(n):
            a = pts[(i - 1) % n] if (closed or i > 0) else pts[i]
            b = pts[(i + 1) % n] if (closed or i < n - 1) else pts[i]
            t = b - a
            tangents.append(t.normalized() if t.length > 1e-9 else Vector((0, 0, 1)))
        up = Vector((0, 0, 1)) if abs(tangents[0].z) < 0.9 else Vector((1, 0, 0))
        u = tangents[0].cross(up).normalized()
        rings = []
        for i in range(n):
            t = tangents[i]
            u = (u - t * u.dot(t))
            u = u.normalized() if u.length > 1e-6 else t.orthogonal().normalized()
            v = t.cross(u)
            rings.append([self.bm.verts.new(self._p(pts[i] + (u * math.cos(2 * math.pi * k / segs) + v * math.sin(2 * math.pi * k / segs)) * r))
                          for k in range(segs)])
        for i in range(n if closed else n - 1):
            a, b = rings[i], rings[(i + 1) % n]
            for k in range(segs):
                k2 = (k + 1) % segs
                vs = [a[k], a[k2], b[k2], b[k]]
                if flip:
                    vs.reverse()
                f = self.bm.faces.new(vs)
                f.material_index = slot
                f.smooth = True
                f[self.texel] = texel
        if caps and not closed:
            # close each end with the end ring itself, so the cap meets the tube with no gap
            for i, rev in ((0, True), (n - 1, False)):
                vs = list(rings[i])
                if rev != flip:
                    vs.reverse()
                f = self.bm.faces.new(vs)
                f.material_index = slot
                f.smooth = False
                f[self.texel] = texel * 0.5

    def rbox(self, lo, hi, radius, mat, segs=2, texel=1.0, skip_bottom=False):
        """Box with rounded edges, smooth shaded (cushions, moulded plastic)."""
        lo, hi = Vector(lo), Vector(hi)
        tmp = bmesh.new()
        bmesh.ops.create_cube(tmp, size=1.0)
        size = hi - lo
        bmesh.ops.scale(tmp, vec=size, verts=tmp.verts)
        bmesh.ops.translate(tmp, vec=(lo + hi) / 2, verts=tmp.verts)
        if skip_bottom:
            bottom = [f for f in tmp.faces if f.normal.z < -0.9]
            bmesh.ops.delete(tmp, geom=bottom, context="FACES")
        bmesh.ops.bevel(tmp, geom=list(tmp.edges), offset=min(radius, min(size) * 0.49), segments=segs, profile=0.5, affect="EDGES")
        self._merge(tmp, mat, smooth=True, texel=texel)
        tmp.free()

    def _merge(self, tmp, mat, smooth=False, texel=1.0):
        """Copy a temporary bmesh (local space) into the model, keeping shared vertices."""
        tmp.verts.ensure_lookup_table()
        new = {v.index: self.bm.verts.new(self._p(v.co)) for v in tmp.verts}
        slot = self.slot(mat)
        flip = self._flipped()
        for f in tmp.faces:
            vs = [new[v.index] for v in f.verts]
            if flip:
                vs.reverse()
            try:
                nf = self.bm.faces.new(vs)
            except ValueError:
                continue
            nf.material_index = slot
            nf.smooth = smooth
            nf[self.texel] = texel

    def bulge(self, lo, hi, depth, mat, n=5, art=True, texel=1.0):
        """Rectangle in the local xy plane that swells toward +z in the middle (a CRT face)."""
        x0, y0 = lo
        x1, y1 = hi
        slot = self.slot(mat)
        flip = self._flipped()
        grid = []
        for j in range(n + 1):
            row = []
            for i in range(n + 1):
                u, v = i / n, j / n
                z = depth * (1 - (2 * u - 1) ** 2) * (1 - (2 * v - 1) ** 2) ** 0.8
                row.append((self.bm.verts.new(self._p((x0 + (x1 - x0) * u, y0 + (y1 - y0) * v, z))), (u, v)))
            grid.append(row)
        for j in range(n):
            for i in range(n):
                c = [grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i]]
                if flip:
                    c.reverse()
                f = self.bm.faces.new([v for v, _ in c])
                f.material_index = slot
                f.smooth = True
                f[self.texel] = texel
                if art:
                    for loop, (_, uv) in zip(f.loops, c):
                        loop[self.uv_art].uv = uv

    # ---- helpers ---------------------------------------------------------------------
    def collider(self, lo, hi):
        """A box collider, given in the current frame like the geometry. Under a rotated frame it becomes the
        axis-aligned box around the turned corners."""
        corners = [self._p((x, y, z)) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        self.colliders.append((tuple(min(c[i] for c in corners) for i in range(3)),
                               tuple(max(c[i] for c in corners) for i in range(3))))

    def finish(self):
        mesh = bpy.data.meshes.new(self.name)
        self.bm.normal_update()
        self.bm.to_mesh(mesh)
        obj = bpy.data.objects.new(self.name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        return obj
