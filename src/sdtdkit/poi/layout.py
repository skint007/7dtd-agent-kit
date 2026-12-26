"""Checks from walking finished POIs in the game (v3.5): what a top-down render doesn't show.

  - a TV, a cabinet or a stack of boxes standing in front of a window, or a TV or picture hung over a door
  - clocks hung at knee or chest height, exit signs that aren't over a doorway
  - fences: two runs side by side, a corner with a straight rail in it (one run pokes past the other) or no piece
    at all, a short gap left in a line
  - doors you can walk round (a door with no wall beside it, a gate with a gap in the fence next to it)
  - rooms filled wall to wall, so every path through them is one cell wide
  - a loot room you can walk to from outside without going through the building
  - single doors set side by side where a double door belongs, props in front of or hung on a door, blocks
    floating over a plate laid flat as a mat, bathrooms with no floor left, window openings mixing glass cubes
    and framed panes
  - hollow-top counters without a sink or gas range above them, empty inside corners between perpendicular cabinet
    runs, table umbrellas without a table, exterior doors without steps, paper-thin locked or switch-gated doors

Each `_check(g, ...)` takes design._Grid and returns (stats, findings).
"""

from __future__ import annotations

import re
from collections import Counter, deque

STEP = {"north": (0, 1), "east": (1, 0), "south": (0, -1), "west": (-1, 0)}
DIRS = tuple(STEP.values())
DIRS6 = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))

# Things that stand in a window's way. Not curtains, blinds, trim, cobwebs, window traps, doors or plants.
VIEW_OK = re.compile(r"(?i)curtain|blind|trim|shutter|cobweb|spiderWeb|^trapWindow|oor|^rollUp|sill|^plant|vine|^tree|"
                     r"mushroom|^sleeper|^infestedSleeper|^light|^recessedLight|^cntQuest|^sink|^shower|^tarp|^sign|"
                     r"^chainlink|^bandit|^questGenerator|^projector")    # a projector looks out through its port
# Things hung on a wall that don't belong over or in front of a door (an exit sign does).
HANGS = re.compile(r"^(picture(?!Desk)|painting|poster|signPoster|signBulletin|bulletin|wallClock|wallMirror|mirror|tv|"
                   r"calendar|breakerBox)")       # (shop and restroom signs go over doors)
CLOCK_MIN = 2          # cells between the standing cell and the clock: the third cell up, over a player's head
EXIT_REACH = 2         # an exit sign is over a doorway when the door's top (or an opening) is this many cells below
FENCE_GAP = 3          # a hole of up to this many cells between two lined-up fence ends is a gap, not a driveway
BYPASS_STEPS = 8       # a door whose sides are joined by a walk this short is a door you can step round
BYPASS_INDOOR = 15     # a way into the loot room past the other rooms is a shortcut when it is this short indoors


def _window(g, m):
    from .catalog import NOT_WINDOW
    glass = m.lower().startswith("glass") and m.lower().endswith("block")    # shop-front glass blocks
    return (glass or "window" in m.lower()) and not NOT_WINDOW.search(m) and not g.traits(m)["door"]


def _wall_like(g, c):
    if not g.inb(*c):
        return True                                # the wall runs on past the prefab's edge
    m = g.name(*c)
    return g.solid(*c) or _window(g, m) or g.traits(m)["door"]


def _wall_axis(g, x, y, z):
    """'x' when the wall at (x, y, z) runs east-west (wall-like cells either side along x), 'z' north-south, None."""
    if _wall_like(g, (x - 1, y, z)) and _wall_like(g, (x + 1, y, z)):
        return "x"
    if _wall_like(g, (x, y, z - 1)) and _wall_like(g, (x, y, z + 1)):
        return "z"
    return None


def _blocks_view(g, m):
    if not m or m == "air" or VIEW_OK.search(m):
        return False
    from .design import DEBRIS
    t, p = g.traits(m), g.gd.props(m)
    return t["kind"] == "model" and not DEBRIS.match(m) and p.get("Class") != "Sleeper"    # (TVs are class Light)


def _cells_of(g, par):
    return [par] + [c for c, p in g.parent.items() if p == par]


def windows_and_doors(g) -> tuple[dict, list]:
    """Props in front of windows; hangings and TVs over or in front of doors; clock heights; exit-sign placement."""
    import fronts
    np = g.np
    in_front, win_cells = {}, 0
    over_door, low_clocks, stray_exits, clocks, exits = set(), [], [], 0, 0
    doors = []
    kids = [(c, g.name(*par)) for c, par in g.parent.items() if _window(g, g.name(*par))]   # panes of a wide window
    for x, y, z, n in [(int(x), int(y), int(z), g.name_id(int(g.type[z, y, x]))) for z, y, x in np.argwhere(g.type != 0)] + \
            [(c[0], c[1], c[2], n) for c, n in kids]:
        if (x, y, z) in g.parent and not _window(g, n):
            continue
        if _window(g, n):
            win_cells += 1
            axis = _wall_axis(g, x, y, z)
            dirs = ((0, 1), (0, -1)) if axis == "x" else ((1, 0), (-1, 0)) if axis == "z" else \
                tuple(d for d in DIRS if not _wall_like(g, (x + d[0], y, z + d[1])))   # a corner or a partition end
            for dx, dz in dirs:
                c = (x + dx, y, z + dz)
                if g.inb(*c) and _blocks_view(g, m := g.name(*c)):
                    par = g.parent.get(c, c)
                    under = g.name(par[0], par[1] - 1, par[2])
                    if (g.traits(under)["kind"] == "model" or under.startswith("cnt")) and not m.startswith("tv"):
                        continue                   # a monitor or a lamp on the desk under the sill (a TV still counts)
                    in_front.setdefault(par, (m, (x, y, z)))
        elif n.startswith("wallClock"):
            clocks += 1
            f = y - 1                              # down to the room's floor, past a cabinet or counter under it
            while f > 0 and (not g.solid(x, f, z) or g.name(x, f, z).startswith("cnt")):     # desks are models
                f -= 1
            if y - f - 1 < CLOCK_MIN:
                low_clocks.append((x, y, z))
        elif n.startswith("signExit") and (x, y, z) not in g.parent and (
                int(g.rot[z, y, x]) >= 4 or not fronts.back_at(n, int(g.rot[z, y, x]))):
            exits += 1                             # hung from the ceiling or no known front: a door close below
            def doorway(c):                        # a door, or a two-high opening with wall either side
                m = g.name(*c)
                if g.traits(m)["door"] and "Trim" not in m:
                    return True
                below = (c[0], c[1] - 1, c[2])
                if not (g.inb(*below) and g.passable(*c, doors=False) and g.passable(*below, doors=False)
                        and not g.solid(*below)):
                    return False
                def width(c, a, e):                # clear cells across the way through, wall to wall (cap 12)
                    n = 1
                    for k in (1, -1):
                        for t in range(1, 12):
                            o = (c[0] + k * t * a, c[1], c[2] + k * t * e)
                            if g.solid(*o):
                                break
                            if not g.passable(*o, doors=False):
                                return 99
                            n += 1
                        else:
                            return 99
                    return n
                for a, e in ((1, 0), (0, 1)):      # an opening between jambs into a wider space on one side
                    w = width(c, a, e)
                    if w <= 4 and any(g.passable(c[0] + k * e, c[1], c[2] + k * a, doors=False)
                                      and width((c[0] + k * e, c[1], c[2] + k * a), a, e) > w for k in (1, -1)):
                        return True
                return False
            if not any(doorway((x + i, y - dy, z + j)) for i in (-1, 0, 1) for j in (-1, 0, 1)
                       for dy in range(1, EXIT_REACH + 2)):
                stray_exits.append((x, y, z))
        elif n.startswith("signExit") and (back := fronts.back_at(n, int(g.rot[z, y, x]))):
            exits += 1
            dx, dz = STEP[back]
            ax, az = abs(dz), abs(dx)
            over = False
            for dy in range(1, EXIT_REACH + 1):
                for k in (0, 1, -1):
                    for cx, cz in ((x + dx + k * ax, z + dz + k * az), (x + k * ax, z + k * az)):
                        m = g.name(cx, y - dy, cz)
                        dpar = g.parent.get((cx, y - dy, cz), (cx, y - dy, cz))

                        def same_wall():           # the door hangs in the sign's wall, not in a partition across it
                            return g.inb(*dpar) and int(g.rot[dpar[2], dpar[1], dpar[0]]) % 2 == (0 if dz else 1)
                        if g.traits(m)["door"] and "Trim" not in m and same_wall() or \
                                (cx, cz) != (x + k * ax, z + k * az) and g.inb(cx, y - dy - 1, cz) \
                                and g.solid(cx, y - dy + 1, cz) \
                                and g.passable(cx, y - dy, cz, doors=False) \
                                and g.passable(cx, y - dy - 1, cz, doors=False) and not g.solid(cx, y - dy - 1, cz):
                            over = True
            if not over:
                stray_exits.append((x, y, z))
        if (g.gd.props(n).get("BlockTag") == "Door" and not n.startswith("cnt") and g.traits(n)["kind"] == "model"
                and (x, y, z) not in g.parent):
            doors.append((x, y, z))
    for d in doors:
        cells = _cells_of(g, d)
        top = max(c[1] for c in cells)
        around = set(cells) | {(c[0], top + 1, c[2]) for c in cells if c[1] == top}
        for c in around:
            for dx, dz in DIRS:
                o = (c[0] + dx, c[1], c[2] + dz)
                if o in cells or not g.inb(*o):
                    continue
                par = g.parent.get(o, o)
                if par not in cells and HANGS.match(g.name(*o)):
                    over_door.add(par)
    stats = dict(window_cells=win_cells, props_in_front_of_windows=len(in_front), mounted_over_doors=len(over_door),
                 clocks=clocks, clocks_low=len(low_clocks), exit_signs=exits, exit_signs_off_doorway=len(stray_exits))
    findings = []
    if in_front:
        names = sorted({m for m, _ in in_front.values()})
        findings.append(dict(check="prop-in-front-of-window", severity="warn", cells=sorted(in_front)[:20],
                             message=f"{len(in_front)} props stand or hang right in front of a window ({', '.join(names[:8])}"
                                     f"{', ...' if len(names) > 8 else ''}): from outside the window shows the back of a TV "
                                     "or a cabinet, from inside it can't be seen out of. Put them on a plain stretch of wall; "
                                     "furnish.back_to and face refuse a spot with a window behind or beside the prop."))
    if over_door:
        findings.append(dict(check="mounted-over-door", severity="warn", cells=sorted(over_door)[:20],
                             message=f"{len(over_door)} TVs, pictures, boards, clocks or signs hang in front of a door or on "
                                     "the wall right over it, where the door frame and the way through should be. Only an "
                                     "exit sign goes over a door (furnish.exit_sign). furnish.hang refuses these spots."))
    if low_clocks:
        findings.append(dict(check="clock-too-low", severity="warn", cells=low_clocks[:20],
                             message=f"{len(low_clocks)} of {clocks} wall clocks hang less than {CLOCK_MIN} cells above the "
                                     "floor cell a player stands in. A clock goes high on the wall, in the third cell up or "
                                     "higher, above the pictures (vanilla hangs six in ten there); furnish.hang puts "
                                     "clocks there and refuses them lower."))
    if stray_exits:
        findings.append(dict(check="exit-sign-off-doorway", severity="warn", cells=stray_exits[:20],
                             message=f"{len(stray_exits)} of {exits} exit signs don't hang over a doorway: an exit sign goes "
                                     "on the wall right over the door it marks (vanilla hangs 98% of them over a door or "
                                     "an opening, almost all in the cell above the door's top), not on a blank stretch of wall. furnish.exit_sign(b, door, side) "
                                     "puts it there."))
    return stats, findings


# ---- fences -------------------------------------------------------------------------------------------------------

def _fence(m):
    return m.startswith("chainlinkFence")


# A chain-link piece is a panel on one edge of its cell: the edge opposite its front, so rotation 0 puts it on the
# south edge, then west, north, east. A corner piece is two panels meeting at a cell corner: rotation r on the
# edges of rotations r - 1 and r (0: south and east, joining runs to the west and the north). Measured on v3.5
# vanilla: every corner joins its two runs at exactly those rotations, and a gate turns the way its rails do.
EDGE = {0: "south", 1: "west", 2: "north", 3: "east"}


def _segments(x, z, edge):
    """The panel on one edge of cell (x, z) as a unit segment between two lattice points."""
    return {"south": ((x, z), (x + 1, z)), "north": ((x, z + 1), (x + 1, z + 1)),
            "west": ((x, z), (x, z + 1)), "east": ((x + 1, z), (x + 1, z + 1))}[edge]


def _panels(g, c, m):
    """Unit segments a chain-link piece puts up at cell c; None for a free-standing post."""
    par = g.parent.get(c, c)
    r = int(g.rot[par[2], par[1], par[0]])
    if r >= 4:
        return []
    if "Corner" in m:
        return [_segments(c[0], c[2], EDGE[(r - 1) % 4]), _segments(c[0], c[2], EDGE[r])]
    if re.search(r"Pole0?[23]?(POI)?$", m) and "Rail" not in m and "Plain" not in m:
        return None
    return [_segments(c[0], c[2], EDGE[r])]


def _sides(a, b, y):
    """The two cells either side of the unit segment a-b."""
    (x0, z0), (x1, z1) = sorted((a, b))
    if z0 == z1:
        return [(x0, y, z0), (x0, y, z0 - 1)]
    return [(x0, y, z0), (x0 - 1, y, z0)]


def fence_panels(g) -> dict:
    """{y: (segments, owner, posts)} for the chain-link at each level it stands on: unit segments between lattice
    points, the cell each came from, and the lattice points free-standing posts take."""
    np = g.np
    cells = {}
    for i, m in g.nim.items():
        if _fence(m):
            for z, y, x in np.argwhere(g.type == i):
                c = (int(x), int(y), int(z))
                if not _fence(g.name(c[0], c[1] - 1, c[2])):      # the bottom of each fence, where it meets the ground
                    cells[c] = m
    for c, par in g.parent.items():                                   # the second leaf of a double gate
        m = g.name(*par)
        if _fence(m) and c[1] == par[1]:
            cells[c] = m
    out = {}
    for c, m in cells.items():
        seg, owner, posts, dup = out.setdefault(c[1], (set(), {}, set(), set()))
        ps = _panels(g, c, m)
        if ps is None:
            posts.update({(c[0], c[2]), (c[0] + 1, c[2]), (c[0], c[2] + 1), (c[0] + 1, c[2] + 1)})
            continue
        for s_ in ps:
            s_ = tuple(sorted(s_))
            if s_ in seg:
                dup.add(c)                                            # two panels on one edge
            seg.add(s_)
            owner[s_] = c
    return out


def thin_fences(g) -> tuple[set, set]:
    """Chain-link cells someone can stand in (the panel is on one edge) and the moves the panels stop, as
    frozensets of two neighbouring feet cells, at the fence's level and the one above. Gates are left to the
    walker as doors."""
    cells, moves = set(), set()
    for y, (seg, owner, _posts, _dup) in fence_panels(g).items():
        for s_, c in owner.items():
            if "Door" in g.name(*c):
                continue
            cells.add(c)
            if _fence(g.name(c[0], c[1] + 1, c[2])):
                cells.add((c[0], c[1] + 1, c[2]))
            a, b_ = _sides(*s_, y)
            for h in (0, 1):
                moves.add(frozenset({(a[0], y + h, a[2]), (b_[0], y + h, b_[2])}))
    return cells, moves


def fences(g) -> tuple[dict, list]:
    """Chain-link fence lines side by side, ends that stop next to another line without joining it (a corner
    with the wrong piece, a run poking past the one it meets), and short gaps in a line."""
    panels = fence_panels(g)
    cells = {o for seg, owner, posts, dup in panels.values() for o in owner.values()}
    thin, _moves = thin_fences(g)
    open_at = lambda c: c in thin or g.passable(*c, doors=False)       # noqa: E731  (a fence cell is open but for its edge)
    doubled, loose, gaps = set(), set(), set()
    for y, (seg, owner, posts, dup) in panels.items():
        doubled |= dup
        deg = {}
        for p_, q_ in seg:
            deg[p_] = deg.get(p_, 0) + 1
            deg[q_] = deg.get(q_, 0) + 1
        # parallel lines one cell apart, for two cells or more
        for p_, q_ in seg:
            dx, dz = q_[0] - p_[0], q_[1] - p_[1]                     # along the segment (east or north)
            ox, oz = dz, dx                                           # one cell across it
            o, nxt = ((p_[0] + ox, p_[1] + oz), (q_[0] + ox, q_[1] + oz)), (q_, (q_[0] + dx, q_[1] + dz))
            onx = ((nxt[0][0] + ox, nxt[0][1] + oz), (nxt[1][0] + ox, nxt[1][1] + oz))
            if o in seg and nxt in seg and onx in seg:
                doubled.update(owner[s_] for s_ in ((p_, q_), o, nxt, onx))

        def wall_at(v):                                               # a lattice point on the corner of a wall block
            return any(g.inb(v[0] - i, y, v[1] - j) and g.traits(g.name(v[0] - i, y, v[1] - j))["kind"] == "solid"
                       and not g.passable(v[0] - i, y, v[1] - j, doors=False)
                       and not _fence(g.name(v[0] - i, y, v[1] - j)) for i in (0, 1) for j in (0, 1))
        adj = {}
        for p_, q_ in seg:
            adj.setdefault(p_, set()).add(q_)
            adj.setdefault(q_, set()).add(p_)
        ends = [v for v, n_ in deg.items() if n_ == 1 and v not in posts]
        for v in ends:
            (s_,) = [s_ for s_ in seg if v in s_]
            other = s_[0] if s_[1] == v else s_[1]
            d = (v[0] - other[0], v[1] - other[1])                    # the way the line was going when it stopped
            if wall_at(v):
                continue
            back = (other[0] - d[0], other[1] - d[1])
            stub = deg.get(other, 0) >= 3 or tuple(sorted((other, back))) in seg and deg.get(back, 0) >= 3
            own = {v} | adj[v] | {w for u in adj[v] for w in adj[u]}  # its own line, two panels back
            near = [w for w in deg if w not in own and max(abs(w[0] - v[0]), abs(w[1] - v[1])) == 1]
            ahead = (v[0] + d[0], v[1] + d[1])
            post_ahead = deg.get(ahead) == 1 and any("Pole" in g.name(*owner[t]) for t in seg if ahead in t)
            meant = "Pole" in g.name(*owner[s_]) or post_ahead      # a post at either end: an opening straight
            if meant:                                                 # ahead is meant, a line beside it isn't,
                def across_corner(w):                                 # another run's end post at right angles
                    t = next((t for t in seg if w in t), None)        # (a driveway left at an outside corner)
                    if deg.get(w) != 1 or t is None or "Pole" not in g.name(*owner[t]):
                        return False
                    u = t[0] if t[1] == w else t[1]
                    return (w[0] - u[0]) * d[0] + (w[1] - u[1]) * d[1] == 0
                near = [w for w in near if w != ahead and not across_corner(w)]
            if near or stub:                                          # or pokes a cell or two past a junction
                loose.add(owner[s_])                                  # stops a post's width from another line
                continue
            if meant:
                continue                                              # an opening between posts is meant (a drive)
            for k in range(1, FENCE_GAP + 1):
                w = (v[0] + k * d[0], v[1] + k * d[1])
                if w in deg and any("Pole" in g.name(*owner[t]) for t in seg if w in t):
                    break                                             # it ends at a post: an opening meant so
                if w in deg or wall_at(w):
                    # the cells either side of the missing panels are open ground: a way through
                    sides = [c_ for j in range(k) for c_ in _sides((v[0] + j * d[0], v[1] + j * d[1]),
                                                                    (v[0] + (j + 1) * d[0], v[1] + (j + 1) * d[1]), y)]
                    if all(open_at(c_) and open_at((c_[0], y + 1, c_[2])) for c_ in sides):
                        gaps.update(sides)
                    break
    stats = dict(fence_cells=len(cells), fence_doubled=len(doubled), fence_ends_not_joined=len(loose),
                 fence_gap_cells=len(gaps))
    findings = []
    if doubled:
        findings.append(dict(check="fence-doubled", severity="warn", cells=sorted(doubled)[:20],
                             message=f"{len(doubled)} fence pieces stand a block from another fence line running the same "
                                     "way, or on the same cell edge as another piece: two lines side by side, which reads "
                                     "as a mistake. Where a yard's fence meets the lot's boundary, let one line do for "
                                     "both (exterior.fence takes a path with corners)."))
    if loose:
        findings.append(dict(check="fence-corner", severity="warn", cells=sorted(loose)[:20],
                             message=f"{len(loose)} fence runs stop a post's width from another fence line without "
                                     "joining it: a corner with a straight rail in it pokes past the other run and leaves "
                                     "a gap. A chain-link panel stands on the edge of its cell opposite its front "
                                     "(rotation 0 on the south edge, then west, north, east), so a corner needs "
                                     "chainlinkFenceBottomPlainCorner / TopPlainCorner (rotation r joins the edges of "
                                     "rotations r - 1 and r) or the two runs meeting at a cell corner. exterior.fence "
                                     "lays a path with its corners."))
    if gaps:
        findings.append(dict(check="fence-gap", severity="warn", cells=sorted(gaps)[:20],
                             message=f"{len(gaps)} cells of open ground break a fence line (gaps up to {FENCE_GAP} cells "
                                     "between a fence end and the next fence or wall): a way through beside a gate, or a "
                                     "yard that isn't closed. Close the line, or put a gate in the gap."))
    return stats, findings


# ---- doors you can walk round ---------------------------------------------------------------------------------------

NOT_DOORWAY = re.compile(r"atch|portaPotty|Cabinet|cellarDoor|Diagonal|[sS]hutter")   # hatches, toilets' and cupboards' doors


def _door_groups(g):
    """Door leaves standing together (double doors, gates), as sets of cells at the door's foot. Hatches and doors
    laid on their side (decoration) are left out."""
    np = g.np
    foot, parity = {}, {}
    for z, y, x in np.argwhere(g.type != 0):
        c = (int(x), int(y), int(z))
        n = g.name_id(int(g.type[z, y, x]))
        if (c in g.parent or n.startswith("cnt") or NOT_DOORWAY.search(n) or g.traits(n)["kind"] != "model"
                or int(g.rot[z, y, x]) >= 4):
            continue
        if g.gd.props(n).get("BlockTag") == "Door" or _fence(n) and "Door" in n:
            for o in _cells_of(g, c):
                if o[1] == c[1]:
                    foot[o] = c
                    parity[o] = int(g.rot[z, y, x]) % 2
    groups, seen = [], set()
    for c in foot:
        if c in seen:
            continue
        grp, todo = set(), [c]
        seen.add(c)
        while todo:
            o = todo.pop()
            grp.add(o)
            # leaves of one doorway hang in one wall: side by side along x when turned 0 or 2, along z when 1 or 3
            for dx, dz in (((1, 0), (-1, 0)) if parity[o] == 0 else ((0, 1), (0, -1))):
                nb = (o[0] + dx, o[1], o[2] + dz)
                if nb in foot and nb not in seen and parity[nb] == parity[o]:
                    seen.add(nb)
                    todo.append(nb)
        groups.append(grp)
    return groups, foot


def doors_walked_round(g) -> tuple[dict, list]:
    """Doors with no wall beside them, and doors whose two sides a short walk joins without going through."""
    from .design import DEBRIS, WALL_DECOR
    groups, foot = _door_groups(g)
    diagonal, ends = {}, {}                        # a diagonal roll-up gate: its panel runs corner to corner of its
    for z, y, x in g.np.argwhere(g.type != 0):     # footprint, NW-SE turned 0 or 2 and SW-NE turned 1 or 3
        c = (int(x), int(y), int(z))
        n = g.name_id(int(g.type[z, y, x]))
        if ("Diagonal" in n and c not in g.parent and g.gd.props(n).get("BlockTag") == "Door"
                and int(g.rot[z, y, x]) < 4):
            grp = {o for o in _cells_of(g, c) if o[1] == c[1]}
            x0, x1 = min(o[0] for o in grp), max(o[0] for o in grp)
            z0, z1 = min(o[2] for o in grp), max(o[2] for o in grp)
            r = int(g.rot[z, y, x])
            # the panel runs cell corner to cell corner through these five, overhanging the footprint by half a cell
            # at each end (vanilla walls take the two end cells); the triangles either side of it are open
            (px, pz), (dx, dz) = {0: ((x0 - 1, z1), (1, -1)), 1: ((x0 - 1, z0), (1, 1)),
                                  2: ((x1 + 1, z0), (-1, 1)), 3: ((x1 + 1, z1), (-1, -1))}[r]
            chain = [(px + k * dx, c[1], pz + k * dz) for k in range(5)]
            near = {(o[0] + i, c[1], o[2] + j) for o in chain[1:4] for i, j in DIRS} - set(chain)   # beside it
            side = {o: dx * (o[2] - pz) - dz * (o[0] - px) for o in near}
            diagonal[c] = ([o for o in near if side[o] < 0], [o for o in near if side[o] > 0], chain)
            ends[c] = ((chain[0], chain[1]), (chain[4], chain[3]))
            groups.append(set(chain[1:4]))
    from .design import _trigger_records
    wired = {c for c, r in _trigger_records(g).items() if r["by"]}   # doors a key rack, switch or button opens

    def _closes_side(e):                           # a wall, a fence, or furniture standing beside the door
        m = g.name(*e)
        if not g.passable(*e, doors=False):
            return True
        t = g.traits(m)
        return (t["kind"] == "model" and g.gd.props(m).get("Class") not in ("Sleeper", "Light")
                and not DEBRIS.match(m) and not WALL_DECOR.match(m))
    shut = set()
    for grp in groups:
        for c in grp:
            shut.update((c[0], c[1] + h, c[2]) for h in (0, 1))
    for _, _, chain in diagonal.values():          # the panel, not the footprint's open triangles (nor the end
        shut.update((c[0], c[1] + h, c[2]) for c in chain[1:4] for h in (0, 1))   # cells: half of each is past it)

    import furnish
    from .design import _WalkView
    view = _WalkView(g)
    thin, edges = thin_fences(g)
    walk_kind = {}

    def kind(c):                                   # as the route walker sees it (design's passable lets a player
        if c not in walk_kind:                     # through props the game doesn't, server racks)
            walk_kind[c] = "free" if c in thin else furnish.kind(view, *c)
        return walk_kind[c]

    def free(c):
        return kind(c) in ("free", "door", "ladder", "catwalk")

    def stand(x, y, z, closed):
        return (g.inb(x, y, z) and (x, y, z) not in closed and (x, y + 1, z) not in closed
                and free((x, y, z)) and free((x, y + 1, z)) and (x, y - 1, z) not in thin
                and ((x, y + 1, z) in thin or not furnish.flat_on_floor(view, x, y + 1, z))
                and (kind((x, y, z)) == "catwalk" or kind((x, y - 1, z)) not in ("free", "door")))   # a plate walkway

    panels = fence_panels(g)

    def gate_line(grp, par):
        """A chain-link gate's panel, the side it opens toward, and whether the fence or a wall holds either end."""
        r = int(g.rot[par[2], par[1], par[0]])
        side = EDGE[r]
        segs = {tuple(sorted(_segments(c[0], c[2], side))) for c in grp}
        seg, owner, posts, _ = panels.get(par[1], (set(), {}, set(), set()))
        held = {v for s_ in seg - segs for v in s_} | posts
        ends = [v for v in {v for s_ in segs for v in s_} if sum(v in s_ for s_ in segs) == 1]

        def wall_at(v):
            return any(g.inb(v[0] - i, par[1], v[1] - j) and _closes_side((v[0] - i, par[1], v[1] - j))
                       and not _fence(g.name(v[0] - i, par[1], v[1] - j)) for i in (0, 1) for j in (0, 1))
        return side, any(v in held or wall_at(v) for v in ends)

    def walled(grp, a, o, need=all):
        """The wall row `o` cells off the door (along its normal) closes both ends of the door (need=any: either
        end): vanilla often sets a door in the cell beside the doorway, hung on the edge the two share, so the wall
        runs past one cell over."""
        xs, zs = {c[0] for c in grp}, {c[2] for c in grp}
        y = next(iter(grp))[1]
        if a == "x":
            ends = [(min(xs) - 1, y, z + o) for z in zs] + [(max(xs) + 1, y, z + o) for z in zs]
        else:
            ends = [(x + o, y, min(zs) - 1) for x in xs] + [(x + o, y, max(zs) + 1) for x in xs]
        return need(e in foot or _closes_side(e) for e in ends)
    open_, round_ = [], []
    for grp in groups:
        y = next(iter(grp))[1]
        cell = min(grp)
        par = g.parent.get(cell, cell)
        xs, zs = {c[0] for c in grp}, {c[2] for c in grp}
        limit, outside = BYPASS_STEPS, False
        if par in diagonal:
            def meets(e, n):                       # a wall in the end cell; a fence there with its rail on an edge
                if not g.inb(*e):                  # the panel's end reaches
                    return False
                corner = (max(e[0], n[0]), max(e[2], n[2]))       # the lattice point the panel passes
                for o in (e, (e[0], y, n[2]), (n[0], y, e[2])):  # a rail or gate leaf ending there, by its rotation,
                    for c_ in ((o[0], y + h, o[2]) for h in (0, 1)):   # at any height of the fence
                        if g.inb(*c_) and _fence(g.name(*c_)) and any(corner in s_ for s_ in _panels(g, c_, g.name(*c_)) or ()):
                            return True
                m = g.name(*e)
                return not (e in thin or _fence(m)) and (_closes_side(e) or g.traits(m)["door"])
            if not any(meets(e, n) for e, n in ends[par]):
                open_.append(cell)                 # no wall meets the panel at either end
                continue
            sides = diagonal[par][:2] if all(g.inb(*c) for c in diagonal[par][0]) else diagonal[par][1::-1]
            inner = set(diagonal[par][2][1:4])
            # beside the panel, not behind a rail from it; or a step below that (the gate up on a pad)
            sides = [{(o[0], o[1] - h, o[2]) for o in side for h in (0, 1) if o[1] - h >= 0
                      if any(frozenset({o, (o[0] + i, y, o[2] + j)}) not in edges
                             for i, j in DIRS if (o[0] + i, y, o[2] + j) in inner)} for side in sides]
            start = [c for c in sorted(sides[0]) if stand(*c, shut)] or None   # from all of them: a walled-off
            goal, back = set(sides[1]), set(sides[0])                           # cell hides nothing
            outside = not all(g.inb(*c) for c in goal)
            if (int(g.raw[par[2], par[1], par[0]]) >> 22) & 4:
                limit = None
        elif _fence(g.name(*par)):                 # a gate's panel is on one edge of its cell, like the fence's
            if (int(g.raw[par[2], par[1], par[0]]) >> 22) & 4:
                limit = None                       # a locked or switch-opened gate: any way round, however long
            side, held = gate_line(grp, par)
            if not held:
                open_.append(cell)
                continue
            n = STEP[side]
            near_, far_ = [(c[0] - n[0], y, c[2] - n[1]) for c in grp], [(c[0] + n[0], y, c[2] + n[1]) for c in grp]
            if not all(g.inb(*o) for o in near_):
                near_, far_ = far_, near_
            start = next((o for o in sorted(near_) if stand(*o, shut)), None)
            goal, back = set(far_), set(near_)
            outside = not all(g.inb(*o) for o in far_)     # a gate on the lot's edge: round it means out of the lot
        elif len(xs) > 1 or len(zs) > 1:
            a = "x" if len(xs) > 1 else "z"
        else:                                      # a door turned 0 or 2 hangs in a wall running east-west
            a = "x" if int(g.rot[par[2], par[1], par[0]]) % 2 == 0 else "z"
        if par not in diagonal and not _fence(g.name(*par)):
            n = (0, 1) if a == "x" else (1, 0)

            def doorway(o):                        # the wall row o cells off holds the opening the door closes, not a
                return o == 0 or not all(          # blank run of plain wall (a trim, a window, a cupboard, a riser
                    re.search(r":cube$|^terr", g.name(c[0] + o * n[0], y + h, c[2] + o * n[1]))   # under an opening
                    for c in grp for h in (0, 1))
            o = next((o for o in (0, -1, 1) if walled(grp, a, o) and doorway(o)), None)
            if o is None:
                if not any(walled(grp, b_, k, any) for b_ in ("x", "z") for k in (0, -1, 1)):
                    open_.append(cell)                 # nothing either side: a door standing in a room
                    continue
                o = next((o for o in (0, -1, 1) if walled(grp, a, o, any) and doorway(o)), None)
                if o is None:                      # a door standing in front of a blank wall (vanilla sets garage and
                    if not re.search(r"arage|rollUp|closetDoor", g.name(*par)):   # roll-up doors against walls as
                        # fake fronts, and closet doors on cupboards)
                        open_.append(cell)
                    continue
            far, near = (1, -1) if o == 0 else (1, -2) if o == -1 else (-1, 2)
            sides = [[(c[0] + k * n[0], y, c[2] + k * n[1]) for c in sorted(grp)] for k in (far, near)]
            if not all(g.inb(*c) for c in sides[0]):
                sides.reverse()
            start = next((c for c in sides[0] if stand(*c, shut)), None)
            goal, back = set(sides[1]), set(sides[0])
            if "Gate" in g.name(*par):             # any other make of gate: like a chain-link one
                outside = not all(g.inb(*c) for c in goal)
                if (int(g.raw[par[2], par[1], par[0]]) >> 22) & 4:
                    limit = None
        if start is None or not outside and not any(stand(*o, shut) for o in goal):
            continue
        closed = shut                              # every door shut: a way round, not through the next door along

        def search(start, goal, drops=True):
            starts = start if isinstance(start, list) else [start]
            dist, q = {s_: 0 for s_ in starts}, deque(starts)
            found = None
            while q and found is None:
                c = q.popleft()
                if limit and dist[c] >= limit:
                    continue
                for dx, dz in DIRS:
                    fall = c[1] - 1                    # off an edge: down to where someone lands (a drop into a yard)
                    while (fall > 0 and free((c[0] + dx, c[1], c[2] + dz)) and (c[0] + dx, c[1], c[2] + dz) not in closed
                           and free((c[0] + dx, c[1] + 1, c[2] + dz))   # head room to step off
                           and free((c[0] + dx, fall, c[2] + dz))
                           and (c[0] + dx, fall, c[2] + dz) not in closed and not stand(c[0] + dx, fall, c[2] + dz, closed)):
                        fall -= 1
                    for dy in (0, 1, -1, fall - c[1]) if drops else (0, 1, -1):
                        o = (c[0] + dx, c[1] + dy, c[2] + dz)
                        if o in dist or not stand(*o, closed):
                            continue
                        up = (c[0], c[1] + 2, c[2])
                        if dy == 1 and not (free(up) and (up in thin or not furnish.flat_on_floor(view, *up))):
                            continue
                        if dy == 1 and not g.solid(o[0], o[1] - 1, o[2]) and kind((o[0], o[1], o[2])) != "catwalk":
                            continue                   # a step up onto a block, not onto a prop (over a rack)
                        if frozenset({c, (o[0], c[1], o[2])}) in edges or frozenset({(c[0], o[1], c[2]), o}) in edges:
                            continue                   # through a fence panel
                        dist[o] = dist[c] + 1
                        if o in goal or outside and any(not g.inb(o[0] + i, o[1], o[2] + j)
                                                        and frozenset({o, (o[0] + i, o[1], o[2] + j)}) not in edges
                                                        for i, j in DIRS):
                            found = dist[o]
                            break
                        q.append(o)
                    if found is not None:
                        break
            return found
        # drops (off a ledge into a yard) only for a locked or switch-opened gate, where any way round counts; and not
        # from the yard out to the lot edge, where a drop is a one-way way out
        shut_in = bool((int(g.raw[par[2], par[1], par[0]]) >> 22) & 4) or par in wired   # locked, or a switch's
        found = search(start, goal, drops=(limit is None or shut_in) and not outside)
        if found is None and not outside:          # a drop only works one way: try from the other side too
            other = next((c for c in sorted(goal) if stand(*c, shut)), None) if par not in diagonal else \
                [c for c in sorted(goal) if stand(*c, shut)] or None
            found = search(other, back, drops=limit is None or shut_in) if other else None
        if found is not None:
            round_.append((cell, found))
    stats = dict(door_groups=len(groups), doors_in_the_open=len(open_), doors_walked_round=len(round_))
    findings = []
    if open_:
        findings.append(dict(check="door-in-the-open", severity="warn", cells=sorted(open_)[:20],
                             message=f"{len(open_)} doors or gates stand with no wall, fence or frame on either side: a "
                                     "door in the middle of a room or a yard, usually where the wall it belonged to was "
                                     "never built or was carved away. Build the wall, or take the door out."))
    if round_:
        findings.append(dict(check="door-walked-round", severity="warn", cells=[c for c, _ in sorted(round_)][:20],
                             message=f"{len(round_)} doors or gates can be walked round: with the door shut, its two sides "
                                     f"are {min(s for _, s in round_)}-{max(s for _, s in round_)} steps apart through a gap "
                                     f"beside it (a missing wall cell, a hole in the fence next to a gate; for a locked or "
                                     "switch-opened gate, any way round at all: a yard fence that doesn't close). The door "
                                     "then gates nothing. Close the gap."))
    return stats, findings


# ---- crowded rooms ------------------------------------------------------------------------------------------------

# Measured on 487 v3.5 vanilla quest POIs (2,239 rooms): one POI in nine has a room past all four of these, nearly
# one in four once rooms are found over solid shelving short of the ceiling (_spaces).
CRAMPED_ROOM = 30        # rooms with at least this many floor cells
CRAMPED_FILL = (25, 75)  # ... furniture on this share of the floor (above 75 the walker misreads the floor)
CRAMPED_NARROW = 60      # ... this share of the open floor not part of any 2x2 clear square
CRAMPED_LANES = 50       # ... and this share a one-cell lane with furniture on at least one side


SHELVING = re.compile(r"(?i)shelf|crate|pallet|cabinet|counter|drawer|box")   # never a floor to stand on
SEAT = re.compile(r"(?i)^(theaterSeat|chair|\w*Chair|bench|\w*Bench|couch|sofa|stool|pew)")


def _spaces(g, y) -> list:
    """The rooms at floor level y as a player sees them: the air over head height joins floor cells that solid
    furniture short of the ceiling (block shelving, counters, crates) splits apart, so a room packed with block
    shelving is one room with narrow aisles, not a scatter of small floor patches. A room only two cells high is
    joined over its one-high furniture instead. A block top reached a step at a time from the floor (a raked tier,
    a step, a platform) is floor at another level, not furniture. Returns [{"y", "x", "z", "floor",
    "_cells"}], furniture cells included in `_cells`."""
    import furnish
    from .design import _WalkView
    if y + 1 >= g.sy:
        return []
    view = _WalkView(g)

    def air(x, h, z):                              # room space: not wall or a door; furniture models are in the room
        return (g.inb(x, h, z) and g.inside[z, h, x] and not g.solid(x, h, z)
                and not g.traits(g.name(*g.parent.get((x, h, z), (x, h, z))))["door"])
    floor = {(x, z) for x in range(g.sx) for z in range(g.sz)
             if g.inside[z, y, x] and air(x, y, z) and g.solid(x, y - 1, z)}

    def ceiling(cells):                            # the usual first solid over the floor: the room's ceiling
        hs = []
        for x, z in cells:
            h = y + 1
            while h < min(g.sy, y + 7) and air(x, h, z):
                h += 1
            hs.append(h)
        return sorted(hs)[len(hs) // 2]
    out, seen, col = [], set(), {}
    for start in sorted(floor):
        if start in seen:
            continue
        own, todo = {start}, [start]               # the floor patch it starts from, for its ceiling
        while todo:
            c = todo.pop()
            for dx, dz in DIRS:
                o = (c[0] + dx, c[1] + dz)
                if o in floor and o not in own:
                    own.add(o)
                    todo.append(o)
        # the air under that ceiling, over furniture short of it (two- and three-high shelving, one-high shelving in
        # a room two high), joins floor patches; never the air over the ceiling, which is the storey above
        heads = range(min(ceiling(own) - 1, y + 3), y, -1)

        def open_to(c, h):                         # the cell's own air reaches up to h: from the floor, or from the top
            if (c, h) not in col:                  # of furniture standing on it; not air over a ceiling (a low room
                ok, above = True, False            # beside a double-height hall, the storey above)
                for hh in range(y, h + 1):
                    if air(c[0], hh, c[1]):
                        above = True
                    elif above:
                        ok = False
                        break
                col[(c, h)] = ok and above
            return col[(c, h)]

        def joined(a, b_):
            return a in floor and b_ in floor or any(open_to(a, h) and open_to(b_, h) for h in heads)
        region, todo = set(own), list(own)
        while todo:
            c = todo.pop()
            for dx, dz in DIRS:
                o = (c[0] + dx, c[1] + dz)
                if o not in region and g.inb(o[0], y, o[1]) and joined(c, o):
                    region.add(o)
                    todo.append(o)
        seen |= region
        # floor at other levels: block tops reached a step at a time from the floor (raked tiers, steps, a
        # platform); the rest of what stands solid on the floor is furniture (a shelf top is a jump away)
        def stands(x, z, h):                       # as the route walker sees it: a rack on a plinth is no floor
            return g.inb(x, h + 1, z) and g.inside[z, h, x] and furnish.standable(view, x, h, z)
        reach = {(x, z, y) for x, z in region & floor}
        todo = list(reach)
        while todo:
            x, z, h = todo.pop()
            for dx, dz in DIRS:
                for h2 in (h - 1, h, h + 1):
                    o = (x + dx, z + dz, h2)
                    if (o not in reach and (o[0], o[1]) in region and y <= h2 <= y + 3
                            and stands(o[0], o[1], h2)):
                        reach.add(o)
                        todo.append(o)
        # a raised level is floor where it's wide enough to be one (a tier, a platform: a 2x2 to stand on); a run of
        # one-high shelving can be stepped onto but is still shelving
        raised = set()
        for lvl in {h for _, _, h in reach if h > y}:
            at = {(x, z) for x, z, h in reach if h == lvl and not SHELVING.search(g.name(x, lvl - 1, z))}
            while at:
                grp, todo = {at.pop()}, []
                todo = list(grp)
                while todo:
                    x, z = todo.pop()
                    for dx, dz in DIRS:
                        if (x + dx, z + dz) in at:
                            at.discard((x + dx, z + dz))
                            grp.add((x + dx, z + dz))
                            todo.append((x + dx, z + dz))
                if any({(x + 1, z), (x, z + 1), (x + 1, z + 1)} <= grp for x, z in grp):
                    raised |= grp
                    # and the blocks beside it at the same height with seats on them (a tier's front row)
                    todo = list(grp)
                    while todo:
                        x, z = todo.pop()
                        for dx, dz in DIRS:
                            o = (x + dx, z + dz)
                            if (o in region and o not in raised and g.solid(o[0], lvl - 1, o[1])
                                    and SEAT.match(g.name(*g.parent.get((o[0], lvl, o[1]), (o[0], lvl, o[1]))))):
                                raised.add(o)
                                todo.append(o)
        cells = {c for c in region if c in floor or g.solid(c[0], y, c[1]) and g.solid(c[0], y - 1, c[1])
                 and not g.traits(g.name(c[0], y, c[1]))["door"] and not g.traits(g.name(c[0], y, c[1]))["stair"]
                 and "stairs" not in g.name(*g.parent.get((c[0], y, c[1]), (c[0], y, c[1]))).lower()   # spiral too
                 and c not in raised}
        if not cells & floor:
            continue
        xs, zs = [c[0] for c in cells], [c[1] for c in cells]
        out.append(dict(y=y, x=(min(xs), max(xs)), z=(min(zs), max(zs)), floor=len(cells & floor), _cells=cells))
    return out


def cramped_rooms(g, rooms: list, levels=None) -> tuple[dict, list]:
    """Rooms filled so full that every way through is one cell wide (racks or shelves from wall to wall). Rooms are
    found by `_spaces` at each floor level of `rooms` and `levels` (design's floor levels, so a floor that shelving
    cuts into aisles too small to be rooms is scanned too); it keeps block shelving inside the room it fills."""
    import furnish
    from .design import _WalkView
    view = _WalkView(g)
    out = []
    levels = sorted(set(levels or ()) | {r["y"] for r in rooms})   # a floor split into small aisles has no room
    for r in (sp for y in levels for sp in _spaces(g, y)):
        cells, y = r["_cells"], r["y"]
        if len(cells) < CRAMPED_ROOM or min(r["x"][1] - r["x"][0], r["z"][1] - r["z"][0]) < 3:
            continue
        # as the route walker sees it (design's passable lets a player through props the game doesn't, server racks)
        open_ = {(x, z) for x, z in cells if furnish.standable(view, x, y, z)}
        if not open_:
            continue
        seats = sum(g.name(*g.parent.get((x, y, z), (x, y, z))).startswith("theaterSeat") for x, z in cells - open_)
        if seats * 2 >= len(cells - open_):
            continue                               # an auditorium: rows of seats with legroom are how it's meant
        wide = set()
        for x, z in open_:
            if {(x + 1, z), (x, z + 1), (x + 1, z + 1)} <= open_:
                wide.update({(x, z), (x + 1, z), (x, z + 1), (x + 1, z + 1)})
        fill = 100 * (len(cells) - len(open_)) / len(cells)
        narrow = 100 * (len(open_) - len(wide)) / len(open_)
        # single-file lanes: open cells with something in the way on both sides across the lane, furniture on one
        # side at least (an aisle between two rows, or between a row and the wall)
        room = set(cells)

        def held(c):                               # furniture in the room, or the wall round it
            return c not in open_

        def furn(c):
            return c in room and c not in open_
        lane = {(x, z) for x, z in open_ if any(held(a) and held(b_) and (furn(a) or furn(b_))
                                                 for a, b_ in (((x - 1, z), (x + 1, z)), ((x, z - 1), (x, z + 1))))}
        lanes = 100 * len(lane & (open_ - wide)) / len(open_)
        r["narrow_pct"], r["fill_pct"], r["lane_pct"] = round(narrow), round(fill), round(lanes)
        if CRAMPED_FILL[0] <= fill <= CRAMPED_FILL[1] and narrow >= CRAMPED_NARROW and lanes >= CRAMPED_LANES:
            out.append(r)
    findings = []
    if out:
        findings.append(dict(check="cramped-room", severity="warn",
                             message=f"{len(out)} rooms are filled from wall to wall: furniture takes {CRAMPED_FILL[0]}% or "
                                     f"more of the floor, {CRAMPED_NARROW}% or more of what's left is one cell wide and "
                                     f"{CRAMPED_LANES}% or more runs single file between furniture, or between furniture and "
                                     "the wall, so every way through is a squeeze past the next zombie (nearly one vanilla "
                                     "POI in four has a room like this, counting shelving built from blocks; players call them "
                                     "claustrophobic). Leave a main aisle "
                                     "two cells wide and a clear cell or two along the walls (a real data hall's cold "
                                     "aisle is 1.2 m and its main aisle wider; store aisles are two carts wide).",
                             rooms=[{k: r[k] for k in ("y", "x", "z", "floor", "fill_pct", "narrow_pct", "lane_pct")}
                                    for r in out[:15]]))
    return {"cramped_rooms": len(out)}, findings


# ---- loot room from outside ---------------------------------------------------------------------------------------

ARCH_WIDE = 3          # an opening this wide or narrower in a wall, between two wider spaces, is an arch
ARCH_DEEP = 2          # through a wall this thick


def _arches(g, cells: set, y: int) -> set:
    """The floor cells (x, z) at height `y` in open arches: a run of floor across an opening at most ARCH_WIDE
    wide, through at most ARCH_DEEP of wall (two cells of wall, two high, at each end), with a run of floor at
    least two cells wider on both sides of it."""
    floor = {(x, z) for x, yy, z in cells if yy == y}

    def wall(x, z):
        return all(g.inb(x, y + h, z) and g.solid(x, y + h, z) for h in (0, 1))

    def run(x, z, a):                              # the run of floor through (x, z) along axis a: its two ends
        i, j = (1, 0) if a == "x" else (0, 1)
        lo, hi = (x, z), (x, z)
        while (lo[0] - i, lo[1] - j) in floor:
            lo = (lo[0] - i, lo[1] - j)
        while (hi[0] + i, hi[1] + j) in floor:
            hi = (hi[0] + i, hi[1] + j)
        return lo, hi
    def closed(p, d, a, piers=2):                 # 2: two cells of wall past the run's end p; 1: a one-cell pier and
        q, r = (p[0] + d[0], p[1] + d[1]), (p[0] + 2 * d[0], p[1] + 2 * d[1])   # the next opening past it, two or
        if not wall(*q) or wall(*r) or r not in floor:                          # three wide (an arcade of up to
            return 2 * wall(*q)                                                 # three; not a row of posts; past
        if not piers:                                                           # a one-block front wall, outside)
            return 0
        lo, hi = run(*r, a)
        far = hi if d[0] + d[1] > 0 else lo
        return int(2 <= hi[0] - lo[0] + hi[1] - lo[1] + 1 <= ARCH_WIDE and bool(closed(far, d, a, piers - 1)))
    out = set()
    for a in ("x", "z"):
        i, j = (1, 0) if a == "x" else (0, 1)
        pinched = {}                               # cell -> the wall cells closing the run at each end
        for c in floor:
            lo, hi = run(*c, a)
            w = hi[0] - lo[0] + hi[1] - lo[1] + 1
            ends = closed(lo, (-i, -j), a), closed(hi, (i, j), a)
            if w <= ARCH_WIDE and all(ends) and (w >= 2 or ends == (2, 2)):
                pinched[c] = ((lo[0] - i, lo[1] - j), (hi[0] + i, hi[1] + j))
        seen = set()
        for c in pinched:                          # each opening: pinched cells joined across the wall
            if c in seen:
                continue
            grp, todo = set(), [c]
            seen.add(c)
            while todo:
                o = todo.pop()
                grp.add(o)
                for d in DIRS:
                    nb = (o[0] + d[0], o[1] + d[1])
                    if nb in pinched and nb not in seen:
                        seen.add(nb)
                        todo.append(nb)
            k = 1 if a == "x" else 0               # the axis through the wall
            depth = max(o[k] for o in grp) - min(o[k] for o in grp) + 1
            w = max(o[1 - k] for o in grp) - min(o[1 - k] for o in grp) + 1
            sides = []
            for o in grp:                          # floor beyond either face of the wall, and how wide it is there
                for s in (-1, 1):
                    nb = (o[0] + s * j, o[1] + s * i)
                    if nb in floor and nb not in grp:
                        lo, hi = run(*nb, a)
                        sides.append((s, hi[0] - lo[0] + hi[1] - lo[1] + 1))
            def lintel(o):                         # the wall rises to a lintel over it: not a gap in a run of shelving
                h = next((h for h in (2, 3, 4) if g.inb(o[0], y + h, o[1]) and g.solid(o[0], y + h, o[1])), None)
                return h is not None and all(g.inb(e[0], y + k, e[1]) and g.solid(e[0], y + k, e[1])
                                             for e in pinched[o] for k in range(h + 1))
            if depth <= ARCH_DEEP and all(map(lintel, grp)) and {s for s, wide in sides if wide >= w + 2} == {-1, 1}:
                out |= grp
    return out


def _loot_core(g, loot: dict, thin=frozenset()) -> tuple[set, set]:
    """The loot room's cells short of any arch out of it, and the standing room past its arches: the room's flood
    runs through open arches (and over walls by the air above them), so a gallery an arch joins to the stash room
    would count as loot room, and a way in through the gallery as a shortcut."""
    cells = set(loot.get("_cells", set()))
    y = min((c[1] for c in cells), default=0)       # the floor the room's flood started on
    cut = _arches(g, cells, y) | _arches(g, cells, y + 1)     # and over a step up
    cells |= {c for c in thin if y <= c[1] <= y + 3}    # a chain-link cage stands in the loot room, not round it

    def stand(c):                                   # head room over it and something under foot
        up = (c[0], c[1] + 1, c[2])
        return (c in cells and (c[0], c[1] - 1, c[2]) not in cells and (c[0], c[2]) not in cut
                and (up in cells or c[1] + 1 > y + 3 and g.passable(*up, doors=False)))
    standing = {c for c in cells if stand(c)}
    seeds = [o for x, sy, z in loot["stash"] if abs(sy - y) <= 1 for i, j in DIRS for dy in (-1, 0, 1)
             if (o := (x + i, sy + dy, z + j)) in standing]
    core, todo = set(seeds), list(seeds)
    while todo:                                     # walk it: a step up or down at a time
        o = todo.pop()
        for i, j in DIRS:
            for dy in (0, 1, -1):
                nb = (o[0] + i, o[1] + dy, o[2] + j)
                if nb in standing and nb not in core:
                    core.add(nb)
                    todo.append(nb)
    if not core:                                    # nowhere to stand by the stash
        return set(), set()
    cols = {(x, z) for x, _, z in core}
    free = {(x, z) for x, _, z in standing} - cols  # the floor through the arches (not shelf tops out of reach)
    rest, todo = set(), [(a[0] + i, a[1] + j) for a in cut for i, j in DIRS if (a[0] + i, a[1] + j) in free]
    while todo:
        o = todo.pop()
        if o in rest:
            continue
        rest.add(o)
        todo += [(o[0] + i, o[1] + j) for i, j in DIRS if (o[0] + i, o[1] + j) in free]
    cols |= {(x + i, z + j) for x, z in cols for i, j in DIRS} - rest   # and its edge: switches, furniture, walls
    band = {}                                       # each column's own floor (or its neighbour's), not a loft over it
    for x, yy, z in core:
        lo, hi = band.get((x, z), (yy, yy))
        band[x, z] = (min(lo, yy), max(hi, yy))
    for x, z in cols - set(band):
        near = [band[o] for o in ((x + i, z + j) for i, j in DIRS) if o in band]
        band[x, z] = (min(b_[0] for b_ in near), max(b_[1] for b_ in near)) if near else (y, y)
    return ({c for c in cells if (c[0], c[2]) in cols and band[c[0], c[2]][0] - 1 <= c[1] <= band[c[0], c[2]][1] + 1},
            {c for c in cells if (c[0], c[2]) in rest})

def loot_from_outside(g, loot: dict, gates: dict, rooms: list) -> tuple[dict, list]:
    """Can a player walk to the loot room from outside the lot without going through the building? Walks from every
    cell on the lot's edge that can be stepped into from beyond it, with locked doors shut, a switch- or key-opened
    door open only once its control is reached outside the loot room, and windows whole: first with every other
    room off limits, then (in a POI of 4+ rooms) with one other room allowed at a time. Also reports the shortest
    walk's figures. Not walkable at all (a locked door on every way in) passes."""
    import furnish
    from .design import _WalkView, _lies_flat
    def indoors(x, y, z, reach=1):                 # marked inside, or over a floor marked inside (some prefabs mark
        if g.inside[z, y, x]:                      # only the floor): the first solid block below, marked, with
            return True                            # nothing marked under it (not a roof over a marked room)
        for h in range(1, reach + 1):
            if y - h < 0:
                return False
            if g.solid(x, y - h, z):               # (through an unmarked plate laid on the marked slab)
                if not g.inside[z, y - h, x] and y - h > 0 and _lies_flat(g.name(x, y - h, z), int(g.rot[z, y - h, x])):
                    h += 1
                    if not g.solid(x, y - h, z):   # a slab under the plate, not a room's air
                        return False
                return bool(g.inside[z, y - h, x]) and not (y - h > 0 and g.inside[z, y - h - 1, x]
                                                            and not g.solid(x, y - h - 1, z))
            if g.inside[z, y - h, x] and reach > 1:    # the room's own air, marked lower down (not under a plate)
                return True
        return False
    if not loot or loot.get("open") and not any(indoors(*c) for c in loot["stash"]):
        return {}, []                              # a stash out in the open: there is no building to go through
    view = _WalkView(g)
    thin, edges = thin_fences(g)
    walkable = ("free", "door", "ladder", "catwalk")

    def kind(c):
        return "free" if c in thin else furnish.kind(view, *c)

    def stand(c):
        x, y, z = c
        up = (x, y + 1, z)
        return (kind(c) in walkable and kind(up) in walkable and (up in thin or not furnish.flat_on_floor(view, *up))
                and (kind(c) == "catwalk" or kind((x, y - 1, z)) not in ("free", "door")))
    locked = []
    for z, y, x in g.np.argwhere(g.type != 0):
        c = (int(x), int(y), int(z))
        if c not in g.parent and g.traits(g.name(*c))["door"] and (int(g.raw[c[2], c[1], c[0]]) >> 22) & 4:
            locked.append(c)
    shut = set(locked) | set(gates)
    shut_cells = furnish._door_cells(view, shut)
    starts = []
    for x in range(g.sx):
        for z in range(g.sz):
            if x not in (0, g.sx - 1) and z not in (0, g.sz - 1):
                continue
            # the lowest place to stand at the lot's edge that someone beyond it can step into: the ground (not a
            # fence top, a car roof or a pilaster), not behind a fence panel on the lot line, not a shut door
            for y in range(max(1, -g.yoffset), g.sy - 1):       # not under the world's ground (YOffset)
                c = (x, y, z)
                if (indoors(x, y, z) or not stand(c) or c in shut_cells
                        or kind(c) != "catwalk" and kind((x, y - 1, z)) not in ("floor", "block")):   # or a plate bridge
                    continue
                if y > max(1, -g.yoffset) + 1 and not g.name(x, y - 1, z).startswith("terr"):
                    break                          # a roof or a wall top reaching the lot line, not the ground
                if any(not g.inb(x + i, y, z + j) and frozenset({c, (x + i, y, z + j)}) not in edges for i, j in DIRS):
                    starts.append(c)
                break
    if not starts:
        return {}, []
    escaped = bool(loot.get("open"))
    if escaped:                                    # the room's flood ran out of a doorway: flood it again indoors
        y0 = min(c[1] for c in loot["_cells"]) if loot.get("_cells") else min(c[1] for c in loot["stash"])
        todo = [(x + i, sy - h, z + j) for x, sy, z in loot["stash"] for i, j in DIRS for h in (0, 1)]   # or off a
        y0 -= 1                                                                                          # plinth
        inner = set()
        while todo:
            c = todo.pop()
            if (c not in inner and g.inb(*c) and y0 <= c[1] <= y0 + 4                    # inside, or over a floor
                    and indoors(*c, reach=4)
                    and (g.passable(*c, doors=False) or re.search(r"[dD]oorTrim", g.name(*c)))):
                inner.add(c)
                todo += [(c[0] + d[0], c[1] + d[1], c[2] + d[2]) for d in DIRS6]
        loot = dict(loot, _cells=inner)
        escaped = not inner
    target, beyond = _loot_core(g, loot, thin)             # past an arch out of the stash room: a room on the way
    escaped = escaped or not target and bool(loot.get("open"))
    sy = [c[1] for c in loot["stash"]]                # no standing room found: the flood at the stash's heights
    target = target or {c for c in loot.get("_cells", set()) if min(sy) - 1 <= c[1] <= max(sy) + 1}
    by_stash = set()                               # the walk's own floor is in the target; these are by a stash
    if loot.get("open") and not escaped:           # found indoors: every stash and the cells beside it too (not
        by_stash = {(x + i, sy, z + j) for x, sy, z in loot["stash"] for i, j in DIRS + ((0, 0),)   # round a corner)
                    if g.inb(x + i, sy, z + j) and indoors(x + i, sy, z + j)}
    if escaped:                                    # still nothing indoors to go by: stand by the stash instead
        target = set()
        by_stash = {(x + i, y, z + j) for x, y, z in loot["stash"] for i in (-1, 0, 1) for j in (-1, 0, 1)
                    if g.inb(x + i, y, z + j) and indoors(x + i, y, z + j)}
    target |= {(x, y - 1, z) for x, y, z in target}   # a floor a step below the flood's (a cave, a chair to stand on)
    target |= {(x, y + dy, z) for x, y, z in by_stash for dy in (-1, 0, 1)    # a stash up on a plinth or a step,
               if g.inb(x, y + dy, z) and kind((x, y + dy, z)) in walkable and (   # where someone stands, indoors:
                   indoors(x, y + dy, z) if kind((x, y + dy, z)) != "catwalk"      # a plate only as a floor on a
                   else y + dy > 0 and g.solid(x, y + dy - 1, z) and (indoors(x, y + dy, z) or   # solid block, not
                        g.inb(x, y + dy + 1, z) and g.inside[z, y + dy + 1, x]))}            # an eave or a roof

    def walk(closed, off=()):
        return furnish.walk(view, starts, traps="avoid", closed=sorted(closed), thin=thin, edges=edges,
                            off_limits=(lambda c: c in off) if off else None)
    # A switch- or key-opened door opens once its control is reached without setting foot in the loot room (a
    # control in there opens the way back out, which is fine); the walker's own gates would open it for every
    # start cell as soon as any walk reached it.
    def reach(off=frozenset()):
        """The walk with `off` off limits, after opening every gated door whose control that walk reaches outside
        the loot room; and the first loot-room cell it gets to."""
        closed, opened = set(shut), bool(gates)
        while opened:
            got = walk(closed, set(off) | target)
            opened = {d for d in closed & set(gates) if furnish._reaches(view, got, gates[d])}
            closed -= opened
        got = walk(closed, off)
        reach.closed = closed
        return got, next((c for c in got if c in target), None)
    seen, hit = reach()
    if hit is None:
        return {"loot_room_walkable_from_outside": False}, []
    index = {}
    for i, r in enumerate(rooms):
        for x, z in r.get("_cells", ()):
            index[(x, r["y"], z)] = i
            index.setdefault((x, r["y"] - 1, z), i)   # walked a block lower on floor plates
    loot_rooms = {index[c] for c in target if c in index and c[1] == rooms[index[c]]["y"]}
    big = [i for i, r in enumerate(rooms) if r["floor"] >= 16 and i not in loot_rooms]
    room_cells = {i: {(x, r["y"] - h, z) for x, z in r.get("_cells", ()) for h in (0, 1)}
                  for i, r in enumerate(rooms) if i not in loot_rooms}
    if beyond and not escaped:                     # each space past an arch that's no other room is one on the way
        floor_of = {}
        for x, yy, z in beyond:
            floor_of[x, z] = min(yy, floor_of.get((x, z), yy))
        # less the rooms already found on its own floor (not upstairs or on a mezzanine)
        found = {i: {(x, z) for x, yy, z in cs if (x, z) in floor_of and floor_of[x, z] - 1 <= yy <= floor_of[x, z] + 1}
                 for i, cs in room_cells.items()}
        left = set(floor_of) - set().union(*found.values())
        while left:
            part, todo = set(), [left.pop()]
            while todo:
                o = todo.pop()
                part.add(o)
                for i, j in DIRS:
                    if (o[0] + i, o[1] + j) in left:
                        left.discard((o[0] + i, o[1] + j))
                        todo.append((o[0] + i, o[1] + j))
            # the rest of a room already found (a split-level gallery's landing), or a room of its own
            touch = [i for i in found if any((x + i_, z + j) in found[i] for x, z in part for i_, j in DIRS)]
            key = touch[0] if len(touch) == 1 else None    # between two rooms: a room of its own
            if key is None and len(part) < 4 and not touch:   # a threshold, not a room
                continue
            if key is None:
                key = ("beyond", min(part))
                room_cells[key] = set()
                big += [key] if len(part) >= 16 else []
            room_cells[key] |= {c for c in beyond if (c[0], c[2]) in part}
            room_cells[key] |= {(x, yy - 1, z) for x, yy, z in room_cells[key]}   # the floor a walk stands on
            for c in room_cells[key]:              # over the loot room it was part of, if any
                if index.get(c, key) == key or index[c] in loot_rooms:
                    index[c] = key
    path, c = [], hit
    while c is not None:
        path.append(c)
        c = seen[c]
    passed = {index[c] for c in path if c in index and index[c] not in loot_rooms}
    indoor = sum(1 for c in path if indoors(*c))
    every = set().union(*room_cells.values()) if room_cells else set()
    def short(off):
        """The loot-room cell a walk with `off` off limits reaches within BYPASS_INDOOR steps indoors, or None:
        rooms joined by open arches count as one, so a long way through them is the route, not a way round."""
        got, cell = reach(off)
        if cell is None:
            return None
        # walk again counting only steps indoors: the way in with the fewest of them, not the shortest (a courtyard
        # reached through two indoor cells is a way round, however far across it is)
        got = furnish.walk(view, starts, traps="avoid", closed=sorted(reach.closed), thin=thin, edges=edges,
                           off_limits=(lambda c: c in off) if off else None,
                           cost=lambda c: int(indoors(*c)))
        cell = next((c for c in got if c in target), None)
        steps, c = 0, cell
        while c is not None:
            steps += indoors(*c)
            c = got[c]
        return cell if steps <= BYPASS_INDOOR else None
    least, way = None, None
    if len(big) >= 1:                              # a way in past no other room at all
        way = short(every)
        least = 0 if way else None
    if least is None and len(big) >= 3:            # or past just one of them
        for i in big[:60]:
            way = short(every - room_cells[i])
            if way:
                least = 1
                break
    stats = dict(loot_room_walkable_from_outside=True, rooms_before_loot_from_outside=len(passed),
                 indoor_steps_to_loot_from_outside=indoor, loot_room_reached_past_rooms=least)
    findings = []
    if least is not None:
        findings.append(dict(check="loot-room-from-outside", severity="warn", cells=[way],
                             message=f"A player can walk from the edge of the lot to the loot room past "
                                     f"{'no other room' if least == 0 else 'only one other room'}, with locked doors "
                                     "shut and switch-opened doors closed: round the side and in, skipping the building "
                                     f"(the shortest walk in goes past {len(passed)}, {indoor} steps indoors). Close the "
                                     "way: fence or wall the yard, lock or gate that door (opened from inside, as the way "
                                     "back out), or move the loot room's way in so the route goes through the building. "
                                     "`cells` holds the loot-room cell that walk reaches."))
    return stats, findings


# ---- second walk (Off the Map 2.1.0): doors, mats, bathrooms, glazing ----------------------------------------------

GLASS_CUBE = re.compile(r"(?i)^glass.*block$")     # shop-front glass cubes: one flat sheet per cell, no frame
FIXTURE = re.compile(r"(?i)^(cnt|deco)?(toilet(?!Paper)|bathTub|clawFoot|shower(?!Head|Handle)|urinal)|^(utility|pedestal|wallMount|"
                     r"counterMounted|bathroom)\w*Sink|^sinkBathroom")
BATH_SEED = re.compile(r"(?i)^(cnt|deco)?(toilet(?!Paper)|bathTub|clawFoot|urinal)")
GLASS_CUBES = 6        # glass-cube window cells before it's a glazing choice, not a pane or two
BATH_FIXTURES = 3      # fixture cells (a tub takes two) in a bathroom with no floor: vanilla 19 of 487 POIs
BATH_REACH = 30        # a space round a toilet or tub this big (floor cells, fixtures counted) is a room, not a bathroom


def _leaf_width(g, m):
    return (g.gd.multidim(m) or (1, 1, 1))[0]


def _door_normal(g, grp):
    """(dx, dz) across the doorway: the wall a door group hangs in runs along x for doors turned 0 or 2."""
    xs, zs = {c[0] for c in grp}, {c[2] for c in grp}
    if len(xs) > 1:
        return (0, 1)
    if len(zs) > 1:
        return (1, 0)
    c = min(grp)
    par = g.parent.get(c, c)
    return (0, 1) if int(g.rot[par[2], par[1], par[0]]) % 2 == 0 else (1, 0)


ON_WALL = re.compile(r"(?i)^(tv\w*Wall|picture(?!Desk)|painting|poster|sign|wallClock|wallMirror|mirror|calendar|breakerBox|"
                     r"candleWall|lightSconce|lightPorch|light\w*Wall|wall\w*Light|wallTorch|torchWall|keyRack|powerSwitch|pushButton|fireExtinguisher|bulletin|"
                     r"miniblind|curtain|vent|pipe|conduit|cobweb|spiderWeb|elevatorInside|cntMedicineCabinet)")
CURTAIN = re.compile(r"(?i)^(curtain|drapes|miniblind|blind)")   # hung across a door or a French window on purpose
# things a player walks over or that vanilla itself leaves in doorways all the time (measured on 487 v3.5 quest POIs)
DOORWAY_OK = re.compile(r"^(cntQuest|cntClothesPile|laundryLoose|questGenerator|bathroomStall|cntMedicLootPile|"
                        r"cntBirdnest|cntBagsRandom|decoHandTruck|pallet)")


def _hung_on(g, c, m):
    """The side a wall-mounted prop at c hangs on (its back), or None for a prop standing on the floor."""
    import fronts
    if not ON_WALL.match(m) or CURTAIN.match(m):
        return None
    r = int(g.rot[c[2], c[1], c[0]])
    try:
        return fronts.back_at(m, r) if r < 4 else None
    except Exception:
        return None


def _furniture_in_way(g, m):
    """Furniture standing in a doorway's way: not walls (other checks), doors, sleepers, floor junk, rubble (a
    choked doorway is a set piece), rugs, things hung on a wall, or what vanilla leaves there itself."""
    import furnish
    from .design import DEBRIS
    if not m or m == "air":
        return False
    t, p = g.traits(m), g.gd.props(m)
    if t["door"] or _fence(m) or t["kind"] != "model" and not m.startswith("cnt"):
        return False
    if (p.get("Class") == "Sleeper" or DEBRIS.match(m) or ON_WALL.match(m) or DOORWAY_OK.match(m)
            or m.startswith(furnish.FLOOR_DECOR + ("sleeper", "rubble"))):
        return False
    collide = p.get("Collide")
    return collide is None or "movement" in collide


def doors_and_their_ways(g) -> tuple[dict, list]:
    """Single doors set side by side (a double door belongs there); props hung on a door (in the cell in front of
    or behind it with their back to the door leaf); furniture standing in that cell at foot or head height."""
    from .design import _trigger_records
    groups, _ = _door_groups(g)
    gated = {c for c, r in _trigger_records(g).items() if r["by"]}    # opened by a key rack, switch or button
    pairs, hung, in_way = [], {}, {}
    for grp in groups:
        leaves = {g.parent.get(c, c) for c in grp}
        names = {g.name(*par) for par in leaves}
        stall = any(m.startswith("bathroomStall") for m in names)    # stall rows stand side by side in vanilla
        singles = [par for par in leaves if _leaf_width(g, g.name(*par)) == 1 and not _fence(g.name(*par))
                   and not re.search(r"Gate|rollUp|garage", g.name(*par), re.I)]
        if not stall and any(abs(a[0] - b_[0]) + abs(a[2] - b_[2]) == 1 and a[1] == b_[1]
                             for i, a in enumerate(singles) for b_ in singles[i + 1:]):
            pairs.append(min(grp))
        nx, nz = _door_normal(g, grp)
        door_cells = {o for par in leaves for o in _cells_of(g, par)}
        def shut_off(c):                           # this leaf is locked and nothing opens it: closed on purpose (a
            par = g.parent.get(c, c)               # leaf a key rack or switch opens is still the route)
            return bool((int(g.raw[par[2], par[1], par[0]]) >> 22) & 4) and par not in gated
        def freight(c):                            # goods and belts stand by roll-up and garage doors
            return bool(re.search(r"rollUp|garage", g.name(*g.parent.get(c, c)), re.I))
        for c in grp:
            locked = shut_off(c)
            tall = max(o[1] for o in _cells_of(g, g.parent.get(c, c))) - c[1] + 1   # a roll-up door is three high
            for k in (1, -1):
                for dy in range(max(2, tall)):
                    o = (c[0] + k * nx, c[1] + dy, c[2] + k * nz)
                    if not g.inb(*o):
                        continue
                    par = g.parent.get(o, o)
                    m = g.name(*par)
                    if par in leaves or not m or m == "air":
                        continue
                    back = _hung_on(g, par, m)
                    if back is not None and (o[0] + STEP[back][0], o[1], o[2] + STEP[back][1]) in door_cells:
                        hung.setdefault(par, m)
                    elif dy < 2 and not stall and not locked and not freight(c) and _furniture_in_way(g, m):
                        in_way.setdefault(par, m)
    stats = dict(single_doors_side_by_side=len(pairs), props_hung_on_doors=len(hung), furniture_at_doors=len(in_way))
    findings = []
    if pairs:
        findings.append(dict(check="doors-side-by-side", severity="warn", cells=sorted(pairs)[:20],
                             message=f"{len(pairs)} doorways are two or more single doors set side by side (vanilla: only "
                                     "rows of bathroom stalls). In game that reads as a row of separate doors with no "
                                     "frame between them; the game has a double door for each make "
                                     "(commercialDoorDoubleV2Grey, interiorHouseDoorDoubleWhite, commercialGlassDoorDouble, "
                                     "ironDoorDoubleGrey, oldWoodDoorDouble, ...). Put one double door in a two-wide doorway "
                                     "(furnish.double_door), and split a wider one into doubles with a jamb between them."))
    if hung:
        names = sorted(set(hung.values()))
        findings.append(dict(check="prop-hung-on-door", severity="warn", cells=sorted(hung)[:20],
                             message=f"{len(hung)} wall props hang with their back to a door, so they hang on the door "
                                     f"itself, in the way through it ({', '.join(names[:8])}{', ...' if len(names) > 8 else ''}): "
                                     "a candle or a TV floating in the doorway. Hang them on a plain stretch of wall; "
                                     "furnish.back_to, face and hang refuse the cell either side of a door."))
    if in_way:
        names = sorted(set(in_way.values()))
        findings.append(dict(check="furniture-at-door", severity="warn", cells=sorted(in_way)[:20],
                             message=f"{len(in_way)} pieces of furniture stand in the cell right in front of or behind a "
                                     f"door, where a player coming through walks into them ({', '.join(names[:8])}"
                                     f"{', ...' if len(names) > 8 else ''}). Keep that cell clear to head height, unless it's "
                                     "a deliberate barricade (then use wreckage, rubble or a pallet pile, which this "
                                     "check passes); furnish.back_to and face refuse it, furnish.tidy clears it."))
    return stats, findings


def on_flat_plates(g) -> tuple[dict, list]:
    """Rails in the cell above a plate laid flat on a floor (a mat, a ring's canvas, a roof's
    surface): the plate fills the bottom tenth of its cell, so they float most of a block over it. (Vanilla leaves
    loot bags and dishes over plates in a quarter of its POIs, so loose props aren't counted.)"""
    import shapes
    np = g.np
    floating = []
    for i, m in g.nim.items():
        if ":" not in m or not shapes.known(m):
            continue
        for z, y, x in np.argwhere(g.type == i):
            x, y, z = int(x), int(y), int(z)
            r = int(g.rot[z, y, x])
            if r >= 24 or y + 1 >= g.sy or y < 1 or not g.solid(x, y - 1, z):
                continue                           # a mat lies on a floor; a plate over air is a shelf or a ledge
            lo, hi = shapes.box(m, r)
            if not (lo[1] < 0.05 and hi[1] <= 0.25 and hi[0] - lo[0] > 0.5 and hi[2] - lo[2] > 0.5):
                continue
            above = (x, y + 1, z)
            par = g.parent.get(above, above)
            n = g.name(*par)
            if not n or n == "air" or par[1] <= y or g.traits(n)["door"]:
                continue
            key = n.split(":")[-1].lower()
            if "rail" in key or "baluster" in key:
                floating.append(par)
    floating = sorted(set(floating))
    findings = []
    if floating:
        names = sorted({g.name(*c) for c in floating})
        findings.append(dict(check="on-flat-plate", severity="warn", cells=floating[:20],
                             message=f"{len(floating)} rails stand in the cell above a plate laid flat on "
                                     f"a floor ({', '.join(names[:6])}{', ...' if len(names) > 6 else ''}). The plate is the "
                                     "bottom tenth of its cell, so these float most of a block over it: ring ropes in the "
                                     "air over a mat (vanilla: 13 of 487 POIs). Raise the floor with full blocks "
                                     "instead (a ring is a platform a block high, its posts and ropes standing on it), or "
                                     "leave the plate out under them."))
    return {"rails_on_flat_plates": len(floating)}, findings


def bathrooms_without_floor(g) -> tuple[dict, list]:
    """A bathroom (a space round a toilet or a tub, closed off by walls and doors) whose fixtures take three or more
    cells and leave no cell to stand in. (A toilet closet whose door opens onto the toilet, or a toilet and a sink,
    is vanilla's own; vanilla's bathrooms are tight, so one clear cell passes.)"""
    import furnish
    from .design import _WalkView
    view = _WalkView(g)
    np = g.np
    fixtures = set()
    for i, m in g.nim.items():
        if FIXTURE.match(m):
            fixtures.update((int(x), int(y), int(z)) for z, y, x in np.argwhere(g.type == i))
    fixtures = {g.parent.get(c, c) for c in fixtures}
    fixture_cells = {o for par in fixtures for o in _cells_of(g, par)}

    def room_cell(c):                                  # floor space or a prop on it; not a wall, a door or a stair
        m = g.name(*c)
        if g.traits(m)["door"]:
            return False
        return (g.passable(*c, doors=False) or c in fixture_cells or g.traits(m)["kind"] == "model"
                or furnish.flat_on_floor(view, *c))          # a bath mat
    seen, small = set(), []
    for par in sorted(fixtures):
        if par in seen or not BATH_SEED.match(g.name(*par)):
            continue
        y = par[1]
        region, todo = {par}, [par]
        while todo and len(region) < BATH_REACH:
            c = todo.pop()
            for dx, dz in DIRS:
                o = (c[0] + dx, y, c[2] + dz)
                if o not in region and g.inb(*o) and g.inside[o[2], y, o[0]] and room_cell(o):
                    region.add(o)
                    todo.append(o)
        seen |= region
        if len(region) >= BATH_REACH:
            continue
        fix = {c for c in region if c in fixture_cells}
        stand = [c for c in region if c not in fixture_cells and furnish.standable(view, *c)]
        if len(fix) >= BATH_FIXTURES and not stand:   # a toilet closet, or a toilet and a sink, is vanilla's own
            small.append(dict(at=par, cells=len(region), fixtures=len(fix), standing=len(stand)))
    findings = []
    if small:
        findings.append(dict(check="bathroom-no-floor", severity="warn", cells=[r["at"] for r in small[:20]],
                             message=f"{len(small)} bathrooms fill three or more cells with fixtures and leave no floor to stand on "
                                     "(vanilla: 19 of 487 POIs): "
                                     "the tub, toilet and sink fill the space wall to wall and the door opens onto a fixture. A real small bathroom is about 1.5 x 2.4 m with a "
                                     "clear strip in front of the fixtures: give it at least two clear cells, one of them "
                                     "right inside the door (a 2x3 room takes a tub, a toilet and a sink).",
                             rooms=small[:20]))
    return {"bathrooms_without_floor": len(small)}, findings


def window_glazing(g) -> tuple[dict, list]:
    """Window openings that mix flat glass cubes (glassBusinessBlock and the like) with framed panes: in game each
    reads as a patchwork of dark flat glass and window frames."""
    np = g.np
    cells = {}
    for i, m in g.nim.items():
        if _window(g, m):
            for z, y, x in np.argwhere(g.type == i):
                cells[(int(x), int(y), int(z))] = bool(GLASS_CUBE.match(m))

    def in_wall(c):                                # along the wall through the opening's glass to a jamb at each end;
        x, y, z = c                                # a display case on a counter has open air beside it; a roof or a
        def closed(o):                             # skylight is a sheet, glass or beam on all four sides, sky above
            return o in cells or not g.inb(*o) or g.solid(*o)
        if ((not g.inb(x, y + 1, z) or g.passable(x, y + 1, z, doors=False))
                and all(closed((x + dx, y, z + dz)) for dx, dz in DIRS)):
            return False
        top = y
        while (x, top + 1, z) in cells:
            top += 1

        def jamb(ex, ez):                          # wall (or a door) from the glass's row to over its top, as an
            for h in range(y, top + 2):            # opening's side is; a display case's upright stops at the glass
                if not g.inb(ex, h, ez):
                    continue
                if (ex, h, ez) in cells or not (g.solid(ex, h, ez) or g.traits(g.name(ex, h, ez))["door"]):
                    return False
            return True
        for ax, az in ((1, 0), (0, 1)):
            ends, stops = [], []
            for k in (1, -1):
                ex, ez = x + k * ax, z + k * az
                while (ex, y, ez) in cells:
                    ex, ez = ex + k * ax, ez + k * az
                stops.append((ex, ez, k))
            run = abs(stops[0][0] - stops[1][0]) + abs(stops[0][1] - stops[1][1]) - 1   # glass cells along the axis
            for ex, ez, k in stops:
                lx, lz = ex - k * ax, ez - k * az  # the run's last glass: glazing turning a corner closes it too
                def follow(px, pz, dx, dz, turns):  # glazing carrying on round the turn (and round a bay's second
                    found = set()                   # turn) to jambs: every jamb it reaches
                    for j in (1, -1):
                        tx, tz = px + j * dz, pz + j * dx
                        if (tx, y, tz) not in cells:
                            continue
                        while (tx + j * dz, y, tz + j * dx) in cells:
                            tx, tz = tx + j * dz, tz + j * dx
                        ex2, ez2 = tx + j * dz, tz + j * dx
                        if not g.inb(ex2, y, ez2) or jamb(ex2, ez2):
                            found.add((ex2, ez2))
                        elif turns > 1:
                            found |= follow(tx, tz, j * dz, j * dx, turns - 1)
                    return found
                if not g.inb(ex, y, ez) or jamb(ex, ez):
                    ends.append({(ex, ez)})
                else:
                    ends.append(follow(lx, lz, k * ax, k * az, 3) if run >= 2 else set())
            if any(a != b_ for a in ends[0] for b_ in ends[1]):   # two ends on two jambs: a loop to one column is a case
                return True
        return False
    cells = {c: v for c, v in cells.items() if not v or in_wall(c)}
    seen, mixed, cubes = set(), [], 0
    for c in sorted(cells):
        if c in seen:
            continue
        grp, todo = {c}, [c]
        seen.add(c)
        while todo:
            o = todo.pop()
            for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                n = (o[0] + d[0], o[1] + d[1], o[2] + d[2])
                if n in cells and n not in seen:
                    seen.add(n)
                    grp.add(n)
                    todo.append(n)
        kinds = {cells[o] for o in grp}
        cubes += sum(cells[o] for o in grp)
        if len(kinds) == 2:
            mixed.append(min(grp))
    findings = []
    if mixed:
        findings.append(dict(check="window-mixed-glazing", severity="warn", cells=mixed[:20],
                             message=f"{len(mixed)} window openings mix flat glass cubes (glass...Block) with framed "
                                     "panes (window01 and its broken and boarded forms). In game the cubes read as dark "
                                     "flat sheets beside window frames, a patchwork. Glaze each opening one way: framed "
                                     "panes for shop fronts and houses (break some of them), glass cubes only for a "
                                     "curtain wall or a block-glass strip."))
    walled = sorted(c for c, v in cells.items() if v)
    if len(walled) >= GLASS_CUBES:
        findings.append(dict(check="glass-cube-windows", severity="warn", cells=walled[:20],
                             message=f"{len(walled)} window cells in walls are flat glass cubes (glass...Block). Vanilla glazes with them "
                                     "almost nowhere (one of 487 quest POIs, 18 cells): in game a wall of them reads as dark "
                                     "flat sheets with no frame or mullion, not a shop window. Use framed panes (window01 "
                                     "and its broken and boarded forms) and trim the openings (details.trim_windows)."))
    return {"glass_cube_window_cells": len(walled), "windows_mixed_glazing": len(mixed)}, findings


# ---- third walk: hollow counters, missing corner cabinets, umbrellas, exterior steps, weak gated doors -------------

HOLLOW_COUNTER = re.compile(r"^(cnt)?[Cc]ounterHollowCabinet")
COUNTER_TOP_FIT = ("sinkKitchen", "counterMountedSink", "cntgasRange")
CABINET_RUN = ("cntCabinetBottom", "cntCabinetOldBottom", "cntCounterHollowCabinet", "counterHollowCabinet",
               "cntCabinetGraniteSinkHoleRound", "cntCabinetOldCNRRoundFiller")
EXT_STEP_SKIP = re.compile(r"atch|portaPotty|Cabinet|cellarDoor|Diagonal|[sS]hutter|rollUp|garage|Gate|elevator|trap", re.I)
WEAK_GATE_HP = 100


def counters_and_umbrellas(g) -> tuple[dict, list]:
    """Hollow-top counters without a sink or gas range above them; empty inside corners between perpendicular cabinet
    runs; table umbrellas placed without a table underneath."""
    np = g.np
    hollow_open, cabinets, bad_umbrellas = [], set(), []
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        n = g.name_id(int(g.type[z, y, x]))
        if (x, y, z) in g.parent:
            continue
        if HOLLOW_COUNTER.match(n):
            above = g.name(x, y + 1, z)
            if not above.startswith(COUNTER_TOP_FIT):
                hollow_open.append((x, y, z))
        if n.startswith(CABINET_RUN):
            cabinets.add((x, y, z))
        if n.startswith("umbrellaTable"):
            under = g.name(x, y - 1, z)
            if not under or under == "air" or under.startswith("terr") or under.endswith(":cube"):
                bad_umbrellas.append((x, y, z))
    missing_corners = set()
    for cx, cy, cz in cabinets:
        for dx in (1, -1):
            kx, kz = cx + dx, cz
            if (kx, cy, kz) in cabinets or not g.inb(kx, cy, kz) or g.name(kx, cy, kz) not in ("", "air"):
                continue
            if not g.solid(kx, cy - 1, kz):
                continue
            for dz in (1, -1):
                if ((kx, cy, kz + dz) in cabinets
                        and g.solid(kx + dx, cy, kz) and (kx + dx, cy, kz) not in cabinets
                        and g.solid(kx, cy, kz - dz) and (kx, cy, kz - dz) not in cabinets):
                    missing_corners.add((kx, cy, kz))
    findings = []
    if hollow_open:
        findings.append(dict(check="hollow-counter-open", severity="warn", cells=sorted(hollow_open)[:20],
                             message=f"{len(hollow_open)} hollow-top counter cabinets (cntCounterHollowCabinet* / "
                                     "counterHollowCabinet*) have no sink or gas range above them: their mesh has a "
                                     "rectangular cutout in the top (vanilla covers 99.5% of them with sinkKitchen or "
                                     "cntgasRange*). Use solid counters (cntCabinetBottom* / cntCabinetOldBottom*) "
                                     "anywhere without a drop-in sink or hob."))
    if missing_corners:
        findings.append(dict(check="missing-corner-cabinet", severity="warn", cells=sorted(missing_corners)[:20],
                             message=f"{len(missing_corners)} inside room corners between perpendicular cabinet runs "
                                     "are left empty (vanilla: 1 of 487 quest POIs, 0.2%). Fill the corner with a cabinet "
                                     "(cntCabinetBottomFiller / cntCabinetOldBottom) so the counter wraps cleanly."))
    if bad_umbrellas:
        findings.append(dict(check="umbrella-without-table", severity="warn", cells=sorted(bad_umbrellas)[:20],
                             message=f"{len(bad_umbrellas)} table umbrellas (umbrellaTable*) stand over air, terrain "
                                     "or a plain floor cube without a table underneath (vanilla: 96%+ sit on "
                                     "decoTableRound, decoPicnicTable or a table pillar). Set each on a table."))
    return dict(hollow_counters_open=len(hollow_open), missing_corner_cabinets=len(missing_corners),
                umbrellas_without_table=len(bad_umbrellas)), findings


def hanging_shapes(g) -> tuple[dict, list]:
    """Shapes with air all round them just over a floor (surfaces.floating)."""
    found = g.surface_faults()["floating"]
    findings = []
    for what, text in (("floor", "a slab in the upper half of its cell has nothing under it: a table without legs. Its cell is taken, so legs "
                                 "can't go below it. Build tables with furnish.table (leg pieces at the corners, plates between)"),
                       ("slope", "a shape with a level underside stands over a ramp or wedge, which falls away below it. Put a full block in "
                                 "place of the wedge and build on that, or make the full block itself the seat or post")):
        hits = [f for f in found if f[2] == what]
        if hits:
            names = sorted({n.split(":")[-1] for _, n, *_ in hits})
            findings.append(dict(check="hanging-in-air", severity="warn", cells=[c for c, *_ in hits[:20]], blocks=names,
                                 message=f"{len(hits)} shapes hang {min(f[3] for f in hits)} or more blocks over the {what} and touch nothing "
                                         f"({', '.join(names[:6])}{', ...' if len(names) > 6 else ''}): {text}. Vanilla: 18 of 487 tiered POIs "
                                         "have one."))
    return dict(shapes_hanging=len(found)), findings


def _where_open(gaps):
    n = Counter(side if side in ("top", "bottom") else "side" for v in gaps for side in v)
    return ", ".join(f"{k} at the {what}" for what, k in n.most_common())


def doors_and_panes_in_walls(g) -> tuple[dict, list]:
    """Doors you look past with the door shut, and window panes that don't meet their wall: the leaf or the pane stands at
    another depth in its cell than the wall beside it reaches (surfaces.door_gaps, window_gaps)."""
    faults = g.surface_faults()
    doors, panes = faults["doors"], faults["windows"]
    findings = []
    if doors:
        names = sorted({n for _, n, *_ in doors})
        findings.append(dict(check="door-seen-past", severity="warn", cells=[c for c, *_ in doors[:20]], blocks=names,
                             message=f"{len(doors)} shut doors can be looked past ({_where_open([d[3] for d in doors])}; "
                                     f"{', '.join(names[:6])}{', ...' if len(names) > 6 else ''}): the wall beside the door is a "
                                     "half block, a plate, a window pane or a round log at another depth than the leaf. "
                                     "Most doors stand at one face of their cell (north at rotation 0), glass and garage "
                                     "doors in its middle, trailer doors outside its south face. Turn the door half round or "
                                     "move it a cell so its frame meets the wall, or make the blocks beside and over it "
                                     "full (never a window right next to a door). furnish.door does this; "
                                     f"surfaces.door_gaps measures one. Vanilla: {DOORS_VANILLA}."))
    if proud := faults["proud"]:
        names = sorted({n for _, n, *_ in proud})
        findings.append(dict(check="door-out-of-wall", severity="warn", cells=[c for c, *_ in proud[:20]], blocks=names,
                             message=f"{len(proud)} doors stand out of the wall beside them ({', '.join(names[:6])}"
                                     f"{', ...' if len(names) > 6 else ''}): the wall is thinner than a block and the door is at the other side of "
                                     "its cell, so the frame sticks out or its edge is bare. Turn the door half round, or put the half "
                                     "wall at the door's side of the cell. No turn fits a centred half wall (cubeHalfCentered): use cubeHalf. "
                                     "Making only the blocks round the door full leaves a bulge in the wall. surfaces.door_proud "
                                     "measures one. Vanilla: 25 of 487 tiered POIs have one."))
    if panes:
        names = sorted({n.split(":")[-1] for _, n, *_ in panes})
        findings.append(dict(check="window-off-wall", severity="warn", cells=[c for c, *_ in panes[:20]], blocks=names,
                             message=f"{len(panes)} window panes leave a gap to the wall they stand in "
                                     f"({_where_open([p[3] for p in panes])}; {', '.join(names[:6])}"
                                     f"{', ...' if len(names) > 6 else ''}): the pane is at one face of a wall that is round "
                                     "or half as thick there. Use a pane at the wall's depth: centred (window01, "
                                     "windowIndustrial01Full, windowCentered) in logs and round posts, at the face "
                                     "(windowStore*, windowIndustrial02Full) turned to a half wall's solid side. "
                                     f"furnish.window picks it. Vanilla: {PANES_VANILLA}."))
    return dict(doors_seen_past=len(doors), windows_off_wall=len(panes)), findings


DOORS_VANILLA = "27 of 1,105 POIs have one, jail bars, roll-ups, closet and sliding doors aside"
PANES_VANILLA = "5 of 1,105 POIs have one"


def sinks_in_counters(g) -> tuple[dict, list]:
    """Counter sinks in a counter whose top has no hole for them, or one they don't fill (surfaces.sink_fit)."""
    bad = g.surface_faults()["sinks"]
    findings = []
    if bad:
        pairs = sorted({f"{n} in {under.split(':')[-1]}" for _, n, under, _ in bad})
        findings.append(dict(check="sink-misfit", severity="warn", cells=[c for c, *_ in bad[:20]], blocks=pairs,
                             message=f"{len(bad)} sinks don't fit the counter under them ({', '.join(pairs[:6])}): the top has "
                                     "no hole for the basin, or black gaps show round it. sinkKitchen goes in a square hole "
                                     "(cntCounterHollowCabinet*, :plateCounterSquareHole, :counterWallMountSquare), "
                                     "counterMountedSinkCommercial in a round one (cntCabinetGraniteSinkHoleRound, "
                                     ":plateCounterHole, :counterWallMountRound), both turned the same way. furnish.sink puts "
                                     "the pair in. Vanilla: 1 of its 2,103 counter sinks."))
    return dict(sinks_misfit=len(bad)), findings


def _material_hp(g) -> dict[str, int]:
    """MaxDamage per material id from Data/Config/materials.xml (cached on g.gd), for blocks that omit MaxDamage."""
    cache = vars(g.gd).get("_mat_hp")
    if cache is None:
        import xml.etree.ElementTree as ET
        from pathlib import Path
        from .scripts import gamedata
        cache = {}
        mat_xml = Path(gamedata.GAME) / "Data/Config/materials.xml"
        if mat_xml.is_file():
            try:
                for m in ET.parse(mat_xml).getroot().findall("material"):
                    mid = m.get("id")
                    for prop in m.findall("property"):
                        if prop.get("name") == "MaxDamage" and mid:
                            try:
                                cache[mid] = int(prop.get("value") or "")
                            except ValueError:
                                pass
            except ET.ParseError:
                pass
        g.gd._mat_hp = cache
    return cache


def exterior_steps(g) -> tuple[dict, list]:
    """Ground-level exterior doorways that open onto a 1-2 block drop outside with no steps, porch or ramp.
    Evaluates every foot cell of a doorway (including both leaves of a double door) so orientation never changes
    the result, and reports once per doorway."""
    out = g.outside()
    groups, _ = _door_groups(g)
    no_steps = []
    for grp in groups:
        leaves = {g.parent.get(c, c) for c in grp}
        if any(EXT_STEP_SKIP.search(g.name(*par)) or _fence(g.name(*par)) for par in leaves):
            continue
        nx, nz = _door_normal(g, grp)
        y = next(iter(grp))[1]
        out_drop = []
        exterior = False
        for x, _, z in sorted(grp):
            sides = [(x + nx, y, z + nz), (x - nx, y, z - nz)]
            if not all(g.inb(*s) for s in sides):
                continue
            out_sides = [s for s in sides if out[s[2], s[1], s[0]]]
            in_sides = [s for s in sides if not out[s[2], s[1], s[0]] and g.inside[s[2], s[1], s[0]]]
            if len(out_sides) != 1 or len(in_sides) != 1 or not g.solid(in_sides[0][0], y - 1, in_sides[0][2]):
                continue
            exterior = True
            ox, oy, oz = out_sides[0]
            has_drop = False
            if g.passable(ox, oy, oz, doors=False) and g.passable(ox, oy - 1, oz, doors=False) and not g.solid(ox, oy - 1, oz):
                drop = 0
                while oy - 1 - drop >= 0 and g.passable(ox, oy - 1 - drop, oz, doors=False) and not g.solid(ox, oy - 1 - drop, oz):
                    drop += 1
                has_drop = 1 <= drop <= 2 and oy - 1 - drop >= 0 and g.solid(ox, oy - 1 - drop, oz)
            out_drop.append(has_drop)
        if exterior and out_drop and any(out_drop):
            no_steps.append(min(grp))
    findings = []
    if no_steps:
        findings.append(dict(check="exterior-door-no-steps", severity="warn", cells=sorted(no_steps)[:20],
                             message=f"{len(no_steps)} exterior doors open onto a 1-2 block drop outside with no "
                                     "steps or porch (vanilla: 99.9% of exterior doors are flush with ground or steps): "
                                     "a player has to jump up into the doorway. Add steps, a ramp or a landing outside."))
    return {"exterior_doors_without_steps": len(no_steps)}, findings


def weak_gated_doors(g, gates: dict) -> tuple[dict, list]:
    """Key-rack / switch-gated doors made of paper-thin wood/glass/closet leaves (<= 100 HP) that break in one or
    two hits, defeating the key rack or switch."""
    mat_hp = _material_hp(g)
    weak = []
    for x, y, z in sorted(gates):
        if not g.inb(x, y, z) or (x, y, z) in g.parent:
            continue
        n = g.name(x, y, z)
        p = g.gd.props(n)
        if p.get("BlockTag") != "Door" or n.startswith("cnt") or g.traits(n)["kind"] != "model":
            continue
        if re.search(r"atch|portaPotty|tallCabinet|bathroomStall", n, re.I):
            continue
        raw_hp = p.get("MaxDamage")
        if raw_hp is not None and str(raw_hp).strip():
            try:
                hp = int(raw_hp)
            except ValueError:
                continue
        else:
            hp = mat_hp.get(p.get("Material") or "")
            if hp is None:
                continue
        if hp <= WEAK_GATE_HP:
            weak.append((x, y, z, n, hp))
    findings = []
    if weak:
        blocks = sorted({f"{n} ({hp} HP)" for *_, n, hp in weak})
        findings.append(dict(check="weak-gated-door", severity="warn", cells=[c[:3] for c in sorted(weak)[:20]],
                             blocks=blocks,
                             message=f"{len(weak)} switch- or key-rack-gated doors break in one or two hits "
                                     f"({', '.join(blocks[:6])}): a player can punch straight through instead of "
                                     "finding the key rack or switch (vanilla uses <=100 HP leaves on only 2% of gated "
                                     "doors). Use a sturdy door (commercialDoor* 1000 HP, commercialBulletproofGlassDoor "
                                     "3250 HP, or ironDoor* 5000 HP)."))
    return {"weak_gated_doors": len(weak)}, findings
