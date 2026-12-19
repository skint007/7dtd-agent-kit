"""Measures the geometry of every block shape from the game's own meshes, at rotation 0.

Usage (needs UnityPy, so run it through uv; `7dtd-kit poi shapes --rebuild` does):
  uv run -q --python 3.12 --with UnityPy --with numpy --with pillow --with lz4 --with texture2ddecoder \
      python -I shape_geometry.py <out.json> [extra block names, one per line, in a file]

Covers every shape in shapes.xml plus the named blocks that carry their own shape model (window01, the
destroyed concrete pieces). Per shape, in the unit cell (x east, y up, z north):
  lo, hi   bounding box
  vol      share of the cell it fills (None when the mesh is not a closed solid: panes, fences, decals)
  cen      centre of mass (of the surface when vol is None)
  cover    how much of each cell face it covers, in the order top, bottom, north, west, south, east
  slots    per cell face, the paint slots (T B N W S E, M the middle one) it is drawn from, each with its percent of
           the area that faces that side, where that is not just the face's own slot: "B50N50" for cubeTrimHalfSplit's
           north face (half its trim line), "M85E15" for a window's glass and frame, "N50E50" for wedge60TipCorner's
           top (its two slopes), "N" for a pole drawn from its north slot all round. Slots under 5% are left out.
  split    cell faces with a flat part on the face drawn from more than one slot (a baseboard, a trim line): read by
           catalog.build to find a full cube's front, not written to shapes.json
  edges    sides (S W N E) of the cell where a thin shape stands upright: a catwalk's rails, a railing, a pane
  ends     per cell face (same order as cover), which sixteenths of it the shape closes, as a 16-bit mask: what a
           neighbour meets there. A destroyed piece's tall end closes most of its face, its broken end little.
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]     # run with python -I
import build_scene as bs  # noqa: E402
from gamedata import GameData  # noqa: E402

# cell faces in the paint order used everywhere else: top, bottom, north, west, south, east
PLANES = ((1, 1.0), (1, 0.0), (2, 1.0), (0, 0.0), (2, 0.0), (0, 1.0))
FACING = np.array([(0, 1, 0), (0, -1, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1), (1, 0, 0)], float)
SLOTS = "TBNWSEM"


def face_slots(cross, slot):
    """Per cell face letter, the slots seen from that side as "B50N50" (one slot alone: just its letter), for faces
    not drawn from their own slot alone. cross: the triangles' edge cross products; slot: each one's paint slot
    (0-6). A triangle counts toward a side by its area facing it, so a slope counts from above and from its side."""
    seen = np.clip(cross @ FACING.T, 0, None) / 2                # (n, 6) area facing each side
    out = {}
    for f in range(6):
        area = {SLOTS[s]: float(seen[slot == s, f].sum()) for s in np.unique(slot).tolist()}
        total = sum(area.values())
        if total < 1e-3:
            continue                                            # nothing faces that way: the face's own slot stands
        kept = {k: v for k, v in area.items() if v / total >= 0.05}
        pct = {k: round(100 * v / sum(kept.values())) for k, v in sorted(kept.items(), key=lambda kv: -kv[1])}
        if list(pct) != [SLOTS[f]]:
            out[SLOTS[f]] = next(iter(pct)) if len(pct) == 1 else "".join(f"{k}{v}" for k, v in pct.items())
    return out


def measure(model, offset):
    _solid, faces = bs.shape_model(model, offset)
    if not faces:
        return None
    tris, group = [], []
    for i, (_face, _occ, v, _uv, t) in enumerate(faces):
        tris.append(v[t])
        group += [i] * len(t)
    tri = np.concatenate(tris)                                  # (n, 3, 3)
    group = np.array(group)
    flat = tri.reshape(-1, 3)
    lo, hi = flat.min(0), flat.max(0)
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = np.linalg.norm(cross, axis=1) / 2
    surface = (tri.mean(1) * area[:, None]).sum(0) / max(area.sum(), 1e-9)
    # signed tetrahedra against the cell centre: volume and centre of mass of a closed, outward-wound mesh
    rel = tri - 0.5
    signed = np.einsum("ij,ij->i", rel[:, 0], np.cross(rel[:, 1], rel[:, 2])) / 6
    vol = abs(float(signed.sum()))
    box = float(np.prod(np.maximum(hi - lo, 1e-6)))
    closed = 0.002 < vol <= box * 1.02
    cen = (rel.sum(1) / 4 * signed[:, None]).sum(0) / signed.sum() + 0.5 if closed else surface
    if closed and not ((cen > lo - 0.02).all() and (cen < hi + 0.02).all()):
        closed, cen = False, surface
    cover, split, ends = [], [], []
    grid = (np.arange(4) + 0.5) / 4
    for axis, at in PLANES:
        on = (np.abs(tri[:, :, axis] - at) < 2e-3).all(1)
        cover.append(round(min(1.0, float(area[on].sum())), 2))
        split.append(len(set(group[on].tolist())) > 1)
        # which sixteenths of the cell face the shape closes: bit i * 4 + j, i and j along the two other axes
        u, v = [a for a in range(3) if a != axis]
        mask = 0
        for t in tri[on]:
            a, b2, c = t[:, [u, v]]
            d = (b2[1] - c[1]) * (a[0] - c[0]) + (c[0] - b2[0]) * (a[1] - c[1])
            if abs(d) < 1e-9:
                continue
            for i, gu in enumerate(grid):
                for j, gv in enumerate(grid):
                    l1 = ((b2[1] - c[1]) * (gu - c[0]) + (c[0] - b2[0]) * (gv - c[1])) / d
                    l2 = ((c[1] - a[1]) * (gu - c[0]) + (a[0] - c[0]) * (gv - c[1])) / d
                    if l1 >= -1e-6 and l2 >= -1e-6 and l1 + l2 <= 1 + 1e-6:
                        mask |= 1 << (i * 4 + j)
        ends.append(mask)
    # upright pieces along an edge of the cell (a rail, a pane, a post row): surface above knee height within an
    # eighth of a cell of that side. Only for thin shapes; a cube's faces are walls, not rails.
    edges = ""
    if (not closed or vol < 0.25) and lo[1] < 0.3 and hi[1] > 0.7:      # stands from the floor up, not a moulding
        mid = tri.mean(1)
        up = mid[:, 1] > 0.35
        for letter, near in (("S", mid[:, 2] < 0.12), ("W", mid[:, 0] < 0.12), ("N", mid[:, 2] > 0.88), ("E", mid[:, 0] > 0.88)):
            if float(area[up & near].sum()) >= 0.15:
                edges += letter
    return {"lo": [round(float(c), 3) for c in lo], "hi": [round(float(c), 3) for c in hi],
            "vol": round(vol, 3) if closed else None, "cen": [round(float(c), 3) for c in cen],
            "cover": cover, "slots": face_slots(cross, np.array([faces[i][0] for i in group])),
            "split": "".join("TBNWSE"[i] for i, s in enumerate(split) if s), "edges": edges,
            "ends": ends}


def main():
    out = sys.argv[1]
    extra = [n.strip() for n in open(sys.argv[2], encoding="utf-8")] if len(sys.argv) > 2 else []
    game = GameData()
    result, seen = {}, {}
    todo = [(name, game._props(game.shapes, name)) for name in game.shapes]
    todo += [(name, game.props(name)) for name in extra if name and ":" not in name and name not in game.shapes]
    for name, pr in todo:
        model = pr.get("Model")
        if not model or pr.get("Shape", "New") != "New":
            continue
        key = (model, bs.model_offset(pr))
        if key not in seen:
            try:
                seen[key] = measure(*key)
            except Exception as ex:                 # one unreadable mesh must not lose the rest
                print("  unreadable:", name, ex)
                seen[key] = None
        if seen[key] is None:
            continue
        entry = dict(seen[key])
        if pr.get("ShapeCategories"):
            entry["cat"] = pr["ShapeCategories"]
        result[name] = entry
    json.dump(result, open(out, "w"))
    print(f"{len(result)} shapes -> {out}")


if __name__ == "__main__":
    main()
