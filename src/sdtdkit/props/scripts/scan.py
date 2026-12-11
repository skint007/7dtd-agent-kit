"""Find faces a player would see from behind. The game draws one side of each triangle, so such a face
is a hole: a screen recess wall wound the wrong way, a plate facing down, a slit left open between parts.

    blender -b --factory-startup -P scan.py -- <bake dir> [<bake dir> ...]

For each triangle it casts rays from its centre over a sphere of directions and counts the ones that
escape the model (and the floor it stands on) on its front side and on its back side. A triangle seen
from behind more than from the front is flagged. Faces below a crouching player's eye are only ever
seen from above. Faces seen about as much from both sides (free-standing panels) are listed apart as open_panels. Prints one `PROPKIT_SCAN {json}` line per bake: flagged area and the largest clusters.
"""
import json
import math
import os
import struct
import sys

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def load(path):
    d = open(path, "rb").read()
    if d[:4] != b"CGM1":
        raise ValueError(f"{path} is not a CGM1 mesh")
    nv, ni, nb = struct.unpack_from("<III", d, 4)
    v = np.frombuffer(d, "<f4", nv * 12, 16).reshape(nv, 12)
    i = np.frombuffer(d, "<u4", ni, 16 + nv * 48).reshape(-1, 3)
    return v, i


def directions(n):
    out = []
    for k in range(n):
        z = 1 - 2 * (k + 0.5) / n
        r = math.sqrt(1 - z * z)
        a = k * math.pi * (3 - math.sqrt(5))
        out.append(Vector((r * math.cos(a), z, r * math.sin(a))))  # Unity space: y is up
    return out


D = directions(400)
EYE = 0.9  # a crouching player's eye height


def scan(folder):
    name = os.path.basename(folder.rstrip("/\\"))
    v, idx = load(os.path.join(folder, name + ".cgm"))
    pos = [Vector(p) for p in v[:, :3].tolist()]
    # the floor the model stands on stops anyone looking up into its open underside
    n0 = len(pos)
    floor = [Vector((-8, -0.002, -8)), Vector((8, -0.002, -8)), Vector((8, -0.002, 8)), Vector((-8, -0.002, 8))]
    tree = BVHTree.FromPolygons(pos + floor, idx.tolist() + [[n0, n0 + 1, n0 + 2], [n0, n0 + 2, n0 + 3]])
    flagged, open_panels = [], []
    for t in idx.tolist():
        a, b, c = (pos[j] for j in t)
        n = Vector(v[t, 3:6].mean(axis=0).tolist())
        if n.length < 1e-6:
            continue
        n.normalize()
        area = ((b - a).cross(c - a)).length / 2
        if area < 1e-6:
            continue
        cen = (a + b + c) / 3
        front = back = 0
        for d in D:
            s = n.dot(d)
            if abs(s) < 0.15 or d.y < (0.02 if cen.y < EYE else -0.9):
                continue
            if tree.ray_cast(cen + d * 2e-4 + n * (1e-4 if s > 0 else -1e-4), d)[0] is None:
                if s > 0:
                    front += 1
                else:
                    back += 1
        # A face seen clearly more from behind is wound backwards (or sits by a gap). Roughly even counts mean a
        # free-standing panel, open to both sides; sampling noise must not tip a correct one into a failure.
        if back >= 2 and back > 1.5 * front:
            flagged.append((area, cen, n))
        elif back >= 8:
            # seen clearly from both sides: a free-standing single panel. One side of it is invisible in game, and
            # the scan can't tell which side players are meant to see
            open_panels.append((area, cen, n))
    return {"name": name, "triangles": len(idx), "flagged_triangles": len(flagged),
            "flagged_cm2": round(sum(f[0] for f in flagged) * 1e4, 1), "largest": _clusters(flagged),
            "open_panels": _clusters(open_panels)}


def _clusters(tris):
    groups = {}
    for area, cen, n in tris:
        key = (round(n.x), round(n.y), round(n.z), round(cen.x, 1), round(cen.y, 1), round(cen.z, 1))
        groups[key] = groups.get(key, 0.0) + area
    clusters = []
    for key, area in sorted(groups.items(), key=lambda kv: -kv[1]):
        if area * 1e4 < 1.0 or len(clusters) >= 12:
            continue
        # report in the builder's Blender space (x right, y back, z up), where model code is written
        ux, uy, uz = key[3:]
        nx, ny, nz = key[:3]
        clusters.append({"cm2": round(area * 1e4, 1), "at": [round(-ux, 1), round(-uz, 1), round(uy, 1)],
                         "faces": _facing((-nx, -nz, ny))})
    return clusters


def _facing(n):
    words = {(1, 0, 0): "+x (right)", (-1, 0, 0): "-x (left)", (0, -1, 0): "-y (front)", (0, 1, 0): "+y (back)",
             (0, 0, 1): "+z (up)", (0, 0, -1): "-z (down)"}
    return words.get(tuple(int(x) for x in n), str(tuple(int(x) for x in n)))


for folder in sys.argv[sys.argv.index("--") + 1:]:
    print("PROPKIT_SCAN " + json.dumps(scan(folder)), flush=True)
