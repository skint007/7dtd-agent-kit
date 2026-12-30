"""Measures the geometry of every block shape from the game's own meshes, at rotation 0.

Usage (needs UnityPy, so run it through uv; `7dtd-kit poi shapes --rebuild` does):
  uv run -q --no-project --python 3.12 --with UnityPy==1.25.4 --with numpy --with pillow --with lz4 --with texture2ddecoder \
      python -I shape_geometry.py <out.json> [extra block names, one per line, in a file]
  ... python -I shape_geometry.py --models <models.json> <out.json>
The second form measures the models a call's mods draw (catalog.Names): models.json is a list of
[Model, [ModelOffset x, y, z], [bundle file, prefab] or null for a vanilla model], out.json gets one geometry per model
(null: no mesh to read).
  ... python -I shape_geometry.py --surfaces <surfaces.npz> <file with extra block names>
The third writes the grids scripts/surfaces.py reads: every shape as a 32 x 32 x 32 grid of its cell (True: solid, what
is closed in on all sides counts as solid), every prop model's bounding box, and the doors and sinks as grids of their own.

Covers every shape in shapes.xml plus the named blocks that carry their own shape model (window01, the
destroyed concrete pieces). Per shape, in the unit cell (x east, y up, z north):
  lo, hi   bounding box
  vol      share of the cell it fills (None when the mesh is not a closed solid: panes, fences, decals)
  cen      centre of mass (of the surface when vol is None)
  cover    how much of each cell face it covers, in the order top, bottom, north, west, south, east
  slots    per cell face, the paint slots (T B N W S E, M the middle one) a player looking straight at it sees, each
           with its percent of what shows, where that is not just the face's own slot: "B50N50" for cubeTrimHalfSplit's
           north face (half its trim line), "M85E15" for a window's glass and frame, "N50E50" for wedge60TipCorner's
           top (its two slopes), "N" for a pole drawn from its north slot all round. Slots under 2% are left out.
  hide     for the slots slots lists on another face than their own, as slot and letter pairs ("EOWO"): the game's
           rule for dropping that slot's mesh next to a neighbour (the last occlusion letter of its mesh name,
           BlockShapeNew). Y: next to anything; O, A: next to the same block; H: the same block at the same turn;
           F, P, C: next to a full block or terrain. A run of panels or crown shows no ends between its pieces, nor
           their paint.
  split    cell faces with a flat part on the face drawn from more than one slot (a baseboard, a trim line): read by
           catalog.build to find a full cube's front, not written to shapes.json
  edges    sides (S W N E) of the cell where a thin shape stands upright: a catwalk's rails, a railing, a pane
  ends     per cell face (same order as cover), which sixteenths of it the shape closes, as a 16-bit mask: what a
           neighbour meets there. A destroyed piece's tall end closes most of its face, its broken end little.
  blocks   per axis (x, y, z), the share of the view through the cell along it that the shape's solid parts block
           (an eighth of a cell across or more): how much of what stands behind it, or above it, it hides. A sloped
           roof plate hides all of the sky (y 1); a railing, bars or chain-link hide next to nothing (0-0.1), a
           diagonal plate half half the wall behind it.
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


RAYS = (np.arange(128) + 0.5) / 128                            # a 128 x 128 grid of sight lines per cell face
GRID = np.stack([g.ravel() for g in np.meshgrid(RAYS, RAYS)], 1)
HIDE = "FPACYOHT"                                              # BlockShapeNew's occlusion letters, as build_scene reads them
SOLID = 16                                                     # sight lines across a solid part (an eighth of a cell)


def sight(tri, axis):
    """The sight lines of the cell grid (GRID over the two other axes) along an axis that can meet the triangles, in
    batches: yields (rows, inside, depth), rows the lines' indices in GRID, inside[i, j] when line i passes through
    triangle j and depth[i, j] how far along the axis it meets it there. Triangles seen edge-on are never met.
    tri: (n, 3, 3)."""
    u, v = [a for a in range(3) if a != axis]
    (x0, y0), (x1, y1), (x2, y2) = (tri[:, i][:, [u, v]].T for i in range(3))
    det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    det = np.where(np.abs(det) < 1e-12, np.nan, det)
    flat = tri[:, :, [u, v]].reshape(-1, 2)                     # only sight lines that can meet something
    rows = np.nonzero(((GRID >= flat.min(0) - 1e-9) & (GRID <= flat.max(0) + 1e-9)).all(1))[0]
    for at in range(0, len(rows), 2048):                        # in batches: a mesh can have thousands of triangles
        px, py = GRID[rows[at:at + 2048], :1], GRID[rows[at:at + 2048], 1:]
        l0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / det
        l1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / det
        l2 = 1 - l0 - l1
        yield (rows[at:at + 2048], (l0 >= -1e-9) & (l1 >= -1e-9) & (l2 >= -1e-9),
               l0 * tri[:, 0, axis] + l1 * tri[:, 1, axis] + l2 * tri[:, 2, axis])


def face_slots(tri, cross, slot):
    """Per cell face letter, the slots a player sees from that side as "B50N50" (one slot alone: just its letter),
    for faces not drawn from their own slot alone. Each of a grid of sight lines straight at the face takes the slot
    of the first triangle facing it that it meets, so surfaces hidden behind others count for nothing. tri: (n, 3, 3)
    triangles; cross: their edge cross products; slot: each one's paint slot (0-6). Slots under 2% are left out."""
    out = {}
    for f, (axis, _at) in enumerate(PLANES):
        sign = FACING[f][axis]
        front = cross[:, axis] * sign > 1e-9                     # back faces are culled, as in game
        if not front.any():
            continue                                             # nothing faces that way: the face's own slot stands
        ts = slot[front]
        seen = np.zeros(7, np.int64)
        for _rows, inside, depth in sight(tri[front], axis):
            near = np.where(inside, depth * sign, -np.inf)
            hit = np.isfinite(near.max(1))
            seen += np.bincount(ts[near[hit].argmax(1)], minlength=7)
        if not seen.any():
            continue
        pct = {SLOTS[i]: 100 * int(n) / int(seen.sum()) for i, n in enumerate(seen) if 100 * n >= 2 * seen.sum()}
        total = sum(pct.values())
        pct = {k: round(100 * v / total) for k, v in sorted(pct.items(), key=lambda kv: -kv[1])}
        if list(pct) != [SLOTS[f]]:
            out[SLOTS[f]] = next(iter(pct)) if len(pct) == 1 else "".join(f"{k}{v}" for k, v in pct.items())
    return out


def blocks(tri):
    """Per axis (x, y, z), the share of the view through the cell along it that solid parts of the mesh block:
    parts an eighth of a cell across or more both ways, so bars, rails and wire count for nothing however many
    there are. A diagonal railing meets 54% of the sight lines through it and hides nothing; a diagonal plate half
    meets 50% and hides them. A sloped roof plate hides all of the sky."""
    out = []
    for axis in range(3):
        hit = np.zeros(len(GRID), bool)
        for rows, inside, _depth in sight(tri, axis):
            hit[rows] = inside.any(1)
        c = np.pad(hit.reshape(len(RAYS), len(RAYS)), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        k = SOLID
        full = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k] == k * k     # k x k squares all hit, by corner
        solid = np.zeros_like(full, shape=(len(RAYS), len(RAYS)))
        for i in range(k):                                     # each such square, whole
            for j in range(k):
                solid[i:i + len(full), j:j + len(full)] |= full
        out.append(round(float(solid.mean()), 2))
    return out


def measure(model, offset, mod=None):
    """The geometry of one shape model. mod: (bundle file, prefab name) for a mod's "#@modfolder:" model."""
    _solid, faces = bs.shape_model(model, offset, mod)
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
    slots = face_slots(tri, cross, np.array([faces[i][0] for i in group]))
    letters = {}                                                # paint slot -> the occlusion letter its mesh carries
    for face, occ, *_ in faces:
        letter = next((c for c in reversed(occ) if c in HIDE), "")
        if face < 6 and letter:
            letters.setdefault(SLOTS[face], letter)
    used = {c for f, v in slots.items() for c in v if c in SLOTS and c != f}
    hide = "".join(k + letters[k] for k in SLOTS if k in used and k in letters)       # "EOWO": E and W, rule O
    return {"lo": [round(float(c), 3) for c in lo], "hi": [round(float(c), 3) for c in hi],
            "vol": round(vol, 3) if closed else None, "cen": [round(float(c), 3) for c in cen],
            "cover": cover, "slots": slots, "hide": hide,
            "split": "".join("TBNWSE"[i] for i, s in enumerate(split) if s), "edges": edges,
            "ends": ends, "blocks": blocks(tri)}


def models(jobs, out):
    """Measure the models in jobs (see the module's usage) and write their geometries to `out`, in order."""
    result = []
    for model, offset, mod in json.load(open(jobs, encoding="utf-8")):
        try:
            g = measure(model, tuple(offset), tuple(mod) if mod else None)
        except Exception as ex:                     # one unreadable mesh must not lose the rest
            print("  unreadable:", model, ex)
            g = None
        result.append(g)
    json.dump(result, open(out, "w"))


N = 32                                                         # steps to a cell in surfaces.npz


def samples(tri):
    """Points all over the triangles, no farther than half a step apart, moved a hair in from the face so a wall on the
    boundary of two steps falls in the one it belongs to."""
    size = np.linalg.norm(tri - np.roll(tri, 1, 1), axis=2).max(1)
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    twice = np.linalg.norm(cross, axis=1)
    ok = twice > 1e-10
    tri, size, normal = tri[ok], size[ok], cross[ok] / twice[ok, None]
    cuts, out = np.maximum(1, np.ceil(size * 2 * N)).astype(int), [np.zeros((0, 3))]
    for m in np.unique(cuts):
        i, j = (a.ravel() for a in np.meshgrid(np.arange(m + 1), np.arange(m + 1), indexing="ij"))
        i, j = i[i + j <= m] / m, j[i + j <= m] / m
        w = np.stack([1 - i - j, i, j], 1) * 0.98 + 0.02 / 3
        p = np.einsum("pk,tkc->tpc", w, tri[cuts == m])
        q = p - normal[cuts == m][:, None] * 0.004
        out.append(np.where((p >= 0) & (p < 1) & ((q < 0) | (q >= 1)), p, q).reshape(-1, 3))
    return np.concatenate(out)


def grid(tri, lo, size):
    """The triangles as a grid of `size` steps from step `lo`."""
    v = np.zeros(size, bool)
    q = np.floor(samples(tri) * N).astype(int) - lo
    q = q[((q >= 0) & (q < size)).all(1)]
    v[tuple(q.T)] = True
    return v


def filled(v):
    """The grid with everything that can't be reached from outside it filled in."""
    free = ~np.pad(v, 1)
    out = free.copy()
    out[1:-1, 1:-1, 1:-1] = False
    while True:
        g = out.copy()
        for a in range(3):
            s = np.moveaxis(out, a, 0)
            t = np.moveaxis(g, a, 0)
            t[1:] |= s[:-1]
            t[:-1] |= s[1:]
        g &= free
        if (g == out).all():
            return ~out[1:-1, 1:-1, 1:-1]
        out = g


def surfaces(out, extra):
    """Write surfaces.npz (scripts/surfaces.py)."""
    game = GameData()
    names, index, grids, seen = [], [], {}, {}
    for name, pr in shape_blocks(game, extra):
        key = (pr["Model"], bs.model_offset(pr))
        if key not in seen:
            seen[key] = None
            try:
                faces = bs.shape_model(*key)[1]
                if faces:
                    v = filled(grid(np.concatenate([v[t] for _f, _o, v, _uv, t in faces]), np.zeros(3, int), np.full(3, N)))
                    seen[key] = grids.setdefault(np.packbits(v).tobytes(), len(grids))
            except Exception as ex:                 # one unreadable mesh must not lose the rest
                print("  unreadable:", name, ex)
        if seen[key] is not None:
            names.append(name)
            index.append(seen[key])
    data = {"shapes": np.array(names), "index": np.array(index, "<u2"),
            "voxels": np.frombuffer(b"".join(grids), np.uint8).reshape(len(grids), -1)}
    drawn = {}
    for name in game.blocks:
        pr = game.props(name)
        if pr.get("Shape") == "ModelEntity" and pr.get("Model"):
            whole = pr.get("BlockTag") == "Door" and not name.startswith("cnt") or "sink" in name.lower()
            drawn[pr["Model"]] = drawn.get(pr["Model"], False) or whole
    models_, boxes, whole = [], [], []
    for model in sorted(drawn):
        try:
            tris = [v[t] for _m, v, _uv, t in bs.entity_model(model) if len(t)]
        except Exception as ex:
            print("  unreadable:", model, ex)
            continue
        if not tris:
            continue
        tri = np.concatenate(tris)
        lo, hi = tri.reshape(-1, 3).min(0), tri.reshape(-1, 3).max(0)
        models_.append(model)
        boxes.append([*lo, *hi])
        if drawn[model]:
            first = np.floor(lo * N).astype(int)
            size = np.ceil(hi * N).astype(int) + 1 - first
            data[f"d{len(whole)}"] = np.packbits(grid(tri, first, size))
            data[f"d{len(whole)}_"] = np.array([*first, *size], "<i4")
            whole.append(model)
    data.update(models=np.array(models_), boxes=np.array(boxes, "<f4").round(3), solid_models=np.array(whole))
    np.savez_compressed(out, **data)
    print(f"{len(names)} shapes, {len(models_)} models -> {out}")


def shape_blocks(game, extra):
    """(name, properties) of every shape and the named blocks that carry their own shape model."""
    todo = [(name, game._props(game.shapes, name)) for name in game.shapes]
    todo += [(name, game.props(name)) for name in extra if name and ":" not in name and name not in game.shapes]
    return [(name, pr) for name, pr in todo if pr.get("Model") and pr.get("Shape", "New") == "New"]


def main():
    if sys.argv[1] == "--surfaces":
        return surfaces(sys.argv[2], [n.strip() for n in open(sys.argv[3], encoding="utf-8")])
    if sys.argv[1] == "--models":
        return models(sys.argv[2], sys.argv[3])
    out = sys.argv[1]
    extra = [n.strip() for n in open(sys.argv[2], encoding="utf-8")] if len(sys.argv) > 2 else []
    game = GameData()
    result, seen = {}, {}
    for name, pr in shape_blocks(game, extra):
        key = (pr["Model"], bs.model_offset(pr))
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
