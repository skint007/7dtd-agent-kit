"""Shapes, detail helpers, part stamping and the detail figures `poi design` grades, on tiny prefabs built in a
temp folder. Needs a configured game install (block definitions); skipped without one."""

import sys
from pathlib import Path

import pytest

from sdtdkit import config


def _cfg():
    try:
        cfg = config.load()
        from sdtdkit.poi.analyze import _game, _gamedata
        _game(cfg)
        _gamedata(cfg)            # sets SEVEN_DAYS_TO_DIE for the scripts
        return cfg
    except Exception as e:        # no install on this machine
        pytest.skip(f"no game install configured: {e}")


@pytest.fixture(scope="module")
def kit():
    cfg = _cfg()
    from sdtdkit.poi import scripts
    sys.path.insert(0, str(Path(scripts.__file__).parent))
    import details
    import shapes
    from prefab_builder import Builder, paint
    return cfg, Builder, paint, details, shapes


def _box(Builder, paint, sx=14, sz=12, sy=12, wall="woodShapes:cube"):
    """A one-room building on a slab: walls x 1..sx-2, z 1..sz-2, floor y 1, room y 2-4, ceiling y 5."""
    b = Builder(sx, sy, sz)
    b.props = [("PrefabSize", f"{sx}, {sy}, {sz}"), ("YOffset", "0"), ("DifficultyTier", "1"), ("Tags", "residential")]
    b.fill(0, 0, 0, sx - 1, 0, sz - 1, "terrDirt")
    b.fill(1, 1, 1, sx - 2, 1, sz - 2, wall, 0, paint(75))
    for y in range(2, 5):
        for x in range(1, sx - 1):
            for z in range(1, sz - 1):
                if x in (1, sx - 2) or z in (1, sz - 2):
                    b.put(x, y, z, wall, 0, paint(48))
    b.fill(1, 5, 1, sx - 2, 5, sz - 2, wall, 0, paint(62))
    return b


def _detail(cfg, b, tmp_path, name):
    from sdtdkit.poi import catalog
    base = tmp_path / name
    b.save(str(base))
    return catalog.detail(cfg, base)


# --- shapes: rotations solved from geometry, checked against the ones vanilla uses ---------------------

def test_rotation_tables_match_the_builder(kit):
    import numpy as np
    from poi_edit import rotate
    shapes = kit[4]
    assert len({m.tobytes() for m in shapes.ROT}) == 24
    for r in range(24):
        for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            assert tuple(int(c) for c in shapes.ROT[r] @ np.array(v)) == tuple(rotate(v, r))


def test_rot_toward_matches_vanilla(kit):
    s = kit[4]
    # abandoned_house_01's window, wall to the north: sill 2, lintel 6, strip west of it 6, east of it 2
    assert s.rot_toward("windowTrimBottom", "north", "top") == 2
    assert s.rot_toward("windowTrimBottom", "north", "bottom") == 6
    assert s.rot_toward("windowTrim", "north", "east") == 6
    assert s.rot_toward("woodShapes:windowTrim", "north", "west") == 2
    # crown: rotation r has its wall on south, west, north, east (15,000 vanilla placements); corners likewise
    assert [s.rot_toward("crown", side, "top") for side in ("south", "west", "north", "east")] == [0, 1, 2, 3]
    assert s.rot_toward("crownInsideCorner", "south", "west", "top") == 0
    assert s.rot_toward("crownInsideCorner", "north", "east", "top") == 2
    # flat pieces: upright on the floor, upside down under the ceiling, lying against a wall
    assert s.rot_toward("plate", "bottom") == 0 and s.rot_toward("plate", "top") in range(4, 8)
    assert s.rot_toward("plate", "north") >= 8 and s.rot_toward("cubeHalf", "east") >= 8
    for side in ("north", "east", "south", "west"):
        assert s.lean("plate", s.rot_toward("plate", side)) @ __import__("numpy").array(s.VEC[side]) > 0.4


def test_turn_composes(kit):
    s = kit[4]
    for r in range(32):
        assert s.turn(r, 0) == r and s.turn(s.turn(s.turn(s.turn(r, 1), 1), 1), 1) == r
        assert s.turn(s.turn(r, 1), 2) == s.turn(r, 3)
    assert [s.turn(r, 1) for r in range(4)] == [1, 2, 3, 0]
    assert s.turn_offset((1, 0, 0), 1) == (0, 0, -1)          # east -> south, clockwise from above


# --- details ----------------------------------------------------------------------------------------

def test_baseboard_and_crown(kit):
    cfg, Builder, paint, d, s = kit
    b = _box(Builder, paint)
    b.put(4, 2, 1, "woodShapes:cube", 0, paint(48, north=50))           # drywall on the room side
    base = d.baseboard(b, 2, 11, 2, 9, 2)
    assert len(base) == 2 * 10 + 2 * 8
    assert b.name(4, 2, 1) == "woodShapes:cubeBaseboard" and b.rot(4, 2, 1) == 0         # south wall faces north
    assert b.rot(4, 2, 10) == 2 and b.rot(1, 2, 5) == 1 and b.rot(12, 2, 5) == 3
    tex = int(b.textures[1, 2, 4])
    assert (tex >> 16) & 0xFF == 50 and (tex >> 8) & 0xFF == 0          # room side kept, the board's slot cleared
    # the east wall block is turned to rotation 3, so its own "north" slot now looks west, into the room
    b2 = _box(Builder, paint)
    b2.put(12, 2, 5, "woodShapes:cube", 0, paint(48, west=50))
    d.baseboard(b2, 2, 11, 2, 9, 2)
    assert (int(b2.textures[5, 2, 12]) >> 16) & 0xFF == 50
    top = d.crown(b, 2, 11, 2, 9, 4)
    assert len(top) == 2 * 10 + 2 * 8 - 4
    assert b.name(2, 4, 2) == "woodShapes:crownInsideCorner" and b.rot(2, 4, 2) == 0     # walls south and west
    assert b.name(5, 4, 2) == "woodShapes:crown" and b.rot(5, 4, 2) == 0
    assert b.rot(5, 4, 9) == 2 and b.rot(11, 4, 9) == 2
    assert d.crown(b, 2, 11, 2, 9, 3) == []                             # no ceiling right above: nothing to hang on


def test_stamp_copies_a_part_turned(kit):
    cfg, Builder, paint, d, s = kit
    import os
    from tts import Prefab, read_nim
    from gamedata import GAME
    src = f"{GAME}/Data/Prefabs/Parts/part_porch_01"
    if not os.path.isfile(src + ".tts"):
        pytest.skip("this game build has no part_porch_01")
    p = Prefab(src + ".tts")
    _, nim = read_nim(src + ".blocks.nim")
    b = Builder(12, 8, 12)
    res = b.stamp("part_porch_01", 2, 1, 3)
    assert res["size"] == (p.sx, p.sy, p.sz) and res["skipped"] == 0 and res["placed"] > 10
    for z in range(p.sz):
        for y in range(p.sy):
            for x in range(p.sx):
                raw = int(p.blocks[z, y, x])
                if raw & 0xFFFF and not raw & (1 << 30):
                    assert b.name(2 + x, 1 + y, 3 + z) == nim[raw & 0xFFFF]
                    assert b.rot(2 + x, 1 + y, 3 + z) == (raw >> 16) & 0x1F
    t = Builder(12, 8, 12)
    turned = t.stamp("part_porch_01", 2, 1, 3, turns=1)
    assert turned["size"] == (p.sz, p.sy, p.sx) and turned["placed"] == res["placed"]
    x, y, z = next((x, y, z) for z in range(p.sz) for y in range(p.sy) for x in range(p.sx)
                   if int(p.blocks[z, y, x]) & 0xFFFF and not int(p.blocks[z, y, x]) & (1 << 30))
    raw = int(p.blocks[z, y, x])
    # a quarter turn clockwise: (x, z) -> (z, sx - 1 - x), and the block's own rotation turns with it
    assert t.name(2 + z, 1 + y, 3 + p.sx - 1 - x) == nim[raw & 0xFFFF]
    assert t.rot(2 + z, 1 + y, 3 + p.sx - 1 - x) == s.turn((raw >> 16) & 0x1F, 1)
    again = b.stamp("part_porch_01", 2, 1, 3)
    assert again["placed"] == 0 and again["skipped"] == res["placed"]                    # taken cells are kept


# --- the figures poi design grades ------------------------------------------------------------------

def test_detail_reads_the_parts_of_a_building(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    b = _box(Builder, paint)
    for x in (5, 6):
        for y in (3, 4):
            b.put(x, y, 1, "woodShapes:window01", 0)
    plain = _detail(cfg, b, tmp_path, "plain")
    assert plain["plain_cube_pct"] > 95 and plain["distinct_shapes"] == 2
    assert plain["roof_cells"] == 10 * 8                      # the slab over the room, not the wall tops
    assert plain["floor_cells"] == 10 * 8 and plain["ceiling_cells"] == 10 * 8
    assert plain["wall_in_base_shaped_pct"] == 0 and plain["wall_in_top_shaped_pct"] < 10     # two window cells
    assert plain["wall_out_top_shaped_pct"] == 0 and plain["roof_shaped_pct"] == 0
    assert plain["windows"] == 4 and plain["windows_framed_pct"] == 0 and len(plain["_bare"]["windows"]) == 4
    b.fill(2, 2, 0, 10, 2, 0, "woodShapes:plateTrimSplit")
    assert _detail(cfg, b, tmp_path, "course")["windows_framed_pct"] == 0
    b.clear(2, 2, 0, 10, 2, 0)
    d.window_trim(b, (5, 3, 1), (6, 4, 1), "south")
    d.baseboard(b, 2, 11, 2, 9, 2)
    d.crown(b, 2, 11, 2, 9, 4)
    d.gable_roof(b, 0, 13, 0, 11, 6, ridge="x", ends="woodShapes")
    done = _detail(cfg, b, tmp_path, "detailed")
    assert done["windows_framed_pct"] == 100 and done["_bare"]["windows"] == []
    assert done["wall_in_base_shaped_pct"] > 60 and done["wall_in_top_shaped_pct"] > 45
    assert done["roof_shaped_pct"] > 60 and done["wall_out_top_shaped_pct"] == 100
    assert done["plain_cube_pct"] < plain["plain_cube_pct"] - 20 and done["distinct_shapes"] >= 10


def test_gable_roof_inside_tex_paints_inward_end_faces(kit):
    cfg, Builder, paint, d, s = kit
    from prefab_builder import FACES
    b = _box(Builder, paint)
    d.gable_roof(b, 0, 13, 0, 11, 6, ridge="x", ends="woodShapes",
                 tex=paint(66), ends_tex=paint(25), inside_tex=paint(51))
    # west gable end is x=1 (inward=east), east gable end is x=12 (inward=west)
    def world_face_paint(x, y, z, world_side):
        rot = b.rot(x, y, z)
        tex = int(b.textures[z, y, x])
        # turn_paint(..., 0, rot) undoes block rotation so each slot matches world FACES
        unturned = d.turn_paint(tex, 0, rot) if rot < 4 else tex
        return (unturned >> (8 * FACES.index(world_side))) & 0xFF
    # check a cube inside the west & east gable ends and a sloped wedge on each end
    assert world_face_paint(1, 6, 5, "east") == 51 and world_face_paint(1, 6, 5, "west") == 25
    assert world_face_paint(12, 6, 5, "west") == 51 and world_face_paint(12, 6, 5, "east") == 25
    assert world_face_paint(1, 6, 1, "east") == 51 and world_face_paint(1, 6, 1, "west") == 25
    assert world_face_paint(12, 6, 1, "west") == 51 and world_face_paint(12, 6, 1, "east") == 25
    # non-uniform ends_tex keeps unrelated slots intact, and explicit 0 on inward is preserved
    b2 = _box(Builder, paint)
    d.gable_roof(b2, 0, 13, 0, 11, 6, ridge="x", ends="woodShapes",
                 tex=paint(66), ends_tex=paint(25, east=12, west=24), inside_tex=paint(51, east=0))
    # on west gable end (x=1, inward=east), south-slope wedge (z=1) has rot=2:
    # local slot for world east is west (slot 3 -> 0); local slot for world west is east (slot 5 -> kept as 12!)
    assert b2.rot(1, 6, 1) == 2
    assert (int(b2.textures[1, 6, 1]) >> (8 * FACES.index("west"))) & 0xFF == 0
    assert (int(b2.textures[1, 6, 1]) >> (8 * FACES.index("east"))) & 0xFF == 12
    # on east gable end (x=12, inward=west), world west gets 51 and untouched east stays 12 on rot=0 cube
    assert (int(b2.textures[5, 6, 12]) >> (8 * FACES.index("west"))) & 0xFF == 51
    assert (int(b2.textures[5, 6, 12]) >> (8 * FACES.index("east"))) & 0xFF == 12


def test_indoors_survives_a_doorway_but_not_an_open_front(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import catalog
    from sdtdkit.poi.analyze import _gamedata

    def indoors(b, name):
        base = tmp_path / name
        b.save(str(base))
        return int(catalog.Scan(base, catalog.Names(_gamedata(cfg), catalog.load_shapes())).zones()["in_air"].sum())
    closed = _box(Builder, paint)
    room = 10 * 8 * 3
    assert indoors(closed, "closed") == room
    door = _box(Builder, paint)
    door.put(6, 2, 1, "air")
    door.put(6, 3, 1, "air")
    assert indoors(door, "door") == room + 2                  # the doorway itself is indoors, the room stays so
    front = _box(Builder, paint)
    front.fill(2, 2, 1, 11, 4, 1, "air")                      # the whole south wall gone: a shed open to the weather
    assert indoors(front, "front") < room / 2
    plates = _box(Builder, paint)
    plates.fill(1, 5, 1, 12, 5, 10, "woodShapes:plateWedge60Tip")     # sloped roof plates, no ceiling slab (#74)
    assert indoors(plates, "plates") == room
    plates.fill(1, 5, 1, 12, 5, 10, "woodShapes:plateWedge60Tip", 9)  # the same plates on their side: open sky
    assert indoors(plates, "sideways") == 0
    # bars along the front with a wall a cell behind (#68): a walkway under the roof is outdoors, but a corridor behind
    # barred windows in the outside wall stays indoors
    for bars, inside in (((2, 3, 4, 5, 6, 7, 8, 9, 10, 11), 10 * 6 * 3), ((5, 6, 9, 10), 10 * 7 * 3)):
        b = _box(Builder, paint)
        b.fill(2, 2, 3, 11, 4, 3, "woodShapes:cube")
        for x in bars:
            b.fill(x, 2, 1, x, 4, 1, "steelShapes:barsCentered")
        assert indoors(b, f"bars{len(bars)}") == inside


def test_roof_tells_a_cap_from_a_parapet(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import catalog
    from sdtdkit.poi.analyze import _gamedata
    names = catalog.Names(_gamedata(cfg), catalog.load_shapes())

    def roles(b, name):
        base = tmp_path / name
        b.save(str(base))
        return catalog.Scan(base, names).roles()

    def lot(sx, sz):
        b = Builder(sx, 10, sz)
        b.props = [("PrefabSize", f"{sx}, 10, {sz}"), ("YOffset", "-1"), ("DifficultyTier", "1"), ("Tags", "commercial")]
        b.fill(0, 0, 0, sx - 1, 0, sz - 1, "terrDirt")
        return b

    def canopy(b, x1, z1):
        """A concrete slab at y 5 from (2, 2) to (x1, z1), on posts at its corners."""
        for x in (2, x1):
            for z in (2, z1):
                b.fill(x, 1, z, x, 4, z, "concreteShapes:cube")
        b.fill(2, 5, 2, x1, 5, z1, "concreteShapes:cube")
    # a 16x2 walkway canopy capped with plates is roof on its cap, not top course (#73 b); the cells over the posts
    # have no sheltered air under them
    b = lot(20, 6)
    canopy(b, 17, 3)
    b.fill(2, 6, 2, 17, 6, 3, "concreteShapes:plate")
    r = roles(b, "cap")
    assert r["roof"][2:4, 6, 2:18].sum() == 32 - 4 and not r["roof"][:, 5].any()
    def parapet(b, wide, ring=None):
        """A brick parapet `wide` cells across round the slab at y 5, and a coping at y 7 along one of its rings."""
        for x in range(2, 18):
            for z in range(2, 18):
                k = min(x - 2, 17 - x, z - 2, 17 - z)
                if k < wide:
                    b.put(x, 6, z, "brickShapes:cube")
                if k == ring:
                    b.put(x, 7, z, "brickShapes:cube")
    # a parapet three wide round a 16x16 deck stands on it: top course, never roof (#73 c); the deck is all roof
    b = lot(20, 20)
    canopy(b, 17, 17)
    parapet(b, 3)
    r = roles(b, "parapet")
    assert not r["roof"][:, 6].any() and r["wall_out_top"][:, 6].sum() == 16 * 16 - 10 * 10
    assert r["roof"][5:15, 5, 5:15].all()
    for ring in (1, 2):                               # a coping along its middle or inner ring: it still stands (#109)
        b = lot(20, 20)
        canopy(b, 17, 17)
        parapet(b, 3, ring)
        r = roles(b, f"coping{ring}")
        assert not r["roof"][:, 6:8].any() and r["roof"][5:15, 5, 5:15].all()
    # a rooftop unit near a parapet two wide doesn't cut the deck it stands on short (#109)
    b = lot(20, 20)
    canopy(b, 17, 17)
    parapet(b, 2)
    b.fill(9, 6, 6, 10, 7, 7, "concreteShapes:cube")
    assert not roles(b, "unit")["roof"][:, 6:8].any()
    # the same parapet over a closed room stands on the room's roof (#108)
    b = lot(20, 20)
    b.fill(2, 1, 2, 17, 5, 17, "concreteShapes:cube")
    b.fill(3, 1, 3, 16, 4, 16, "air")
    parapet(b, 3)
    r = roles(b, "room")
    assert not r["roof"][:, 6].any() and r["roof"][5:15, 5, 5:15].all()
    # so it does with a coping along its inner ring, or the ground a block up its walls (#123)
    for case in ("coping", "ground"):
        b = lot(20, 20)
        if case == "ground":
            b.fill(0, 1, 0, 19, 1, 19, "terrDirt")
        b.fill(2, 1, 2, 17, 5, 17, "concreteShapes:cube")
        b.fill(3, 1, 3, 16, 4, 16, "air")
        parapet(b, 3, 2 if case == "coping" else None)
        r = roles(b, f"room-{case}")
        assert not r["roof"][:, 6:8].any() and r["roof"][5:15, 5, 5:15].all(), case
    # or a rooftop unit in its corner, or one that breaks up the deck. The unit is roof itself, and so is a canopy in
    # line with the parapet at its height (#130)
    for lo, hi in ((5, 6), (7, 11)):
        b = lot(20, 27)
        b.fill(2, 1, 2, 17, 5, 17, "concreteShapes:cube")
        b.fill(3, 1, 3, 16, 4, 16, "air")
        parapet(b, 3)
        b.fill(lo, 6, lo, hi, 7, hi, "concreteShapes:cube")
        b.fill(2, 5, 18, 4, 6, 22, "brickShapes:cube")
        for x in (2, 4):
            b.fill(x, 1, 22, x, 4, 22, "concreteShapes:cube")
        r = roles(b, f"room-unit{lo}")["roof"]
        assert r[lo:hi + 1, 7, lo:hi + 1].all() and r[:18, 6:8].sum() == (hi - lo + 1) ** 2 and r[18:22, 6, 3].all()
    # a strip of roof in front of an upper storey is roof: the deck past the storey is no deck of its own (#130)
    b = lot(20, 24)
    b.fill(2, 1, 2, 17, 5, 21, "concreteShapes:cube")
    b.fill(3, 1, 3, 16, 4, 20, "air")
    b.fill(2, 6, 2, 17, 10, 8, "concreteShapes:cube")
    b.fill(2, 7, 2, 17, 10, 4, "air")
    b.fill(3, 7, 6, 16, 9, 7, "air")
    assert roles(b, "strip")["roof"][3:5, 6, 3:17].all()
    # a shed roof along one side of a flat deck steps up like a coping, but it's still roof
    b = lot(20, 20)
    b.fill(2, 1, 2, 17, 5, 17, "concreteShapes:cube")
    b.fill(3, 1, 3, 16, 4, 16, "air")
    b.fill(2, 6, 2, 17, 6, 2, "woodShapes:wedge60Tip")
    b.fill(2, 6, 3, 17, 6, 3, "woodShapes:wedge60")
    b.fill(2, 6, 4, 17, 6, 4, "woodShapes:cube")
    b.fill(2, 7, 4, 17, 7, 4, "woodShapes:wedge60Tip")
    r = roles(b, "shed-roof")["roof"]
    assert r[3, 6, 3:17].all() and r[4, 7, 3:17].all()
    # the ridge of a low pitched roof on posts stands on nothing: its slopes either side are no deck
    b = lot(20, 19)
    canopy(b, 17, 16)
    b.fill(2, 5, 2, 17, 5, 16, "air")
    d.gable_roof(b, 2, 17, 2, 16, 5, ridge="x", pitch="low", shell=False)
    r = roles(b, "ridge")
    top = max(y for y in range(10) if b.name(9, y, 9) not in ("air", ""))
    assert r["roof"][9, top, 2:18].all()
    # a porch roof over open air two deep beside the rooms is roof, all the way to the wall (#99)
    b = lot(20, 20)
    b.fill(3, 1, 6, 16, 1, 15, "woodShapes:cube")
    for y in range(2, 5):
        for x in range(3, 17):
            for z in (6, 15):
                b.put(x, y, z, "woodShapes:cube")
        b.fill(3, y, 6, 3, y, 15, "woodShapes:cube")
        b.fill(16, y, 6, 16, y, 15, "woodShapes:cube")
    b.fill(3, 5, 4, 16, 5, 15, "woodShapes:cube")                     # ceiling and porch roof, z 4-5 over the porch
    b.fill(3, 1, 3, 16, 1, 5, "woodShapes:plate")
    b.fill(3, 2, 3, 3, 4, 3, "woodShapes:pole")
    b.fill(16, 2, 3, 16, 4, 3, "woodShapes:pole")
    b.fill(3, 5, 3, 16, 5, 3, "woodShapes:wedge60Tip", 2)
    b.fill(3, 6, 4, 16, 6, 4, "woodShapes:wedge60", 2)
    b.fill(3, 6, 5, 16, 6, 15, "woodShapes:cube")
    r = roles(b, "porch")
    assert r["roof"][4:6, 6, 3:17].all()


def test_design_names_the_plain_parts(kit):
    cfg = kit[0]
    from sdtdkit.poi.design import DETAIL, _detail_findings
    band = {k: {"p10": 40, "p25": 50, "median": 60, "p75": 70, "p90": 80} for k in DETAIL}
    band["plain_cube_pct"] = {"p10": 24, "p25": 37, "median": 47, "p75": 53, "p90": 57}
    band["distinct_shapes"] = {"p10": 114, "p25": 130, "median": 162, "p75": 194, "p90": 240}
    boxy = dict(structure_cells=5000, plain_cube_pct=90.0, distinct_shapes=49, windows_to_outside=40, windows_framed_pct=10.0,
                roof_cells=800, roof_shaped_pct=1.0, wall_in_top_cells=600, wall_in_top_shaped_pct=8.0,
                wall_out_cells=900, wall_out_shaped_pct=45.0, floor_cells=10)
    found = {f["check"]: f for f in _detail_findings(cfg, boxy, band, 3, {"Tags": "residential"}, {"windows": [(1, 2, 3)]})}
    assert set(found) == {"mostly-plain-cubes", "few-shapes", "plain-roof", "plain-wall-in-top", "windows-unframed"}
    assert "wedge60Tip" in found["plain-roof"]["message"] and "gable_roof" in found["plain-roof"]["message"]
    assert "crown" in found["plain-wall-in-top"]["message"] and "poi palette residential" in found["mostly-plain-cubes"]["message"]
    assert found["windows-unframed"]["cells"] == [(1, 2, 3)]
    fine = dict(boxy, plain_cube_pct=45.0, distinct_shapes=150, windows_framed_pct=80.0, roof_shaped_pct=90.0,
                wall_in_top_shaped_pct=60.0)
    assert _detail_findings(cfg, fine, band, 3, {"Tags": "residential"}, {}) == []
    tiny = dict(boxy, structure_cells=120)                    # a shed is too small to grade by share
    assert "mostly-plain-cubes" not in {f["check"] for f in _detail_findings(cfg, tiny, band, 3, {}, {})}


def test_window_trim_is_not_counted_as_a_window(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi.design import measure
    b = _box(Builder, paint)
    for x in (5, 6):
        for y in (3, 4):
            b.put(x, y, 1, "woodShapes:window01Broken" if x == 5 else "woodShapes:window01", 0)

    def share(name):
        base = tmp_path / name
        b.save(str(base))
        st = measure(cfg, base)["stats"]
        return st["windows"], st["windows_broken_or_boarded_pct"]
    before = share("bare")
    d.window_trim(b, (5, 3, 1), (6, 4, 1), "south")
    assert share("trimmed") == before == (4, 50.0)


def test_wreckage_fits_what_it_touches(kit):
    cfg, Builder, paint, d, s = kit
    import furnish as f
    assert s.faces("cube")["east"] == s.FULL_FACE and s.faces("plate")["top"] == frozenset()
    assert not any(s.faces("arch3mFull").values())
    stand = s.rot_toward("cubeHalf", "south")                 # a half-thick wall flush with the south face
    assert s.faces("cubeHalf", stand)["east"] == frozenset((y, z) for y in (1, 3, 5, 7) for z in (1, 3))
    tall, low = "concreteHalfDestroyed05Right", "concreteHalfDestroyed06"
    b = Builder(12, 6, 6)
    b.fill(0, 0, 0, 11, 0, 5, "concreteShapes:cube")
    for x in (0, 1, 2, 9, 10, 11):                            # a thin parapet along the south edge with a gap in it
        b.put(x, 1, 0, "concreteShapes:cubeHalf", stand)
    for x, name in ((3, tall), (4, low), (8, tall)):          # a random turn each, as the first library had them
        b.put(x, 1, 0, name, 1)
    assert f.settle_wreckage(b, toward={(x, 1, 0): "south" for x in (3, 4, 8)}) >= 2

    def end(x, side):                                         # how much of that end face the piece closes
        return len(s.faces(b.name(x, 1, 0), b.rot(x, 1, 0))[side])
    assert end(3, "west") >= 6 and end(3, "east") <= 1        # tall end on the standing parapet, broken end to the gap
    assert end(8, "east") >= 6 and end(8, "west") <= 1        # and mirrored at the other end of the gap
    assert end(4, "west") <= 1                                # the next piece doesn't rise again behind the first one
    for x in (3, 4, 8):                                       # all still flush with the parapet's outer face
        lo, hi = s.box(b.name(x, 1, 0), b.rot(x, 1, 0))
        assert lo[2] < 0.01 and hi[2] <= 0.51 and lo[1] < 0.01
    assert f.settle_wreckage(b, toward={(x, 1, 0): "south" for x in (3, 4, 8)}) == 0


def test_gable_roof_keeps_an_attic_marked_inside(kit):
    cfg, Builder, paint, d, shapes = kit
    b = Builder(16, 14, 14)
    b.mark_inside(0, 6, 0, 13, 12, 11)                 # a playable attic under the roof
    d.gable_roof(b, 0, 13, 0, 11, 6, ridge="x", ends="woodShapes")
    full = int((b.blocks != 0).sum())
    b2 = Builder(16, 14, 14)
    d.gable_roof(b2, 0, 13, 0, 11, 6, ridge="x", ends="woodShapes")
    assert full == int((b2.blocks != 0).sum())          # marking inside alone changes nothing
    b3 = Builder(16, 14, 14)
    b3.mark_inside(0, 6, 0, 13, 12, 11)
    d.gable_roof(b3, 0, 13, 0, 11, 6, ridge="x", ends="woodShapes", skip_inside=True)
    assert int((b3.blocks != 0).sum()) < full           # opting in leaves the marked cells alone


# --- outside finish: what the outside walls are built and painted in ----------------------------------

def test_outside_finish_reads_the_faces_players_see(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    sided = _detail(cfg, _box(Builder, paint, wall="woodShapes:cube"), tmp_path, "sided")
    assert sided["outside_finish"][0][:2] == ["woodShapes", 48] and sided["outside_bare_concrete_pct"] == 0
    grey = _box(Builder, paint, wall="concreteShapes:cube")
    for y in range(2, 5):                                     # paint the outer faces only: the inside keeps its paint
        for x in range(1, 13):
            grey.put(x, y, 1, "concreteShapes:cube", 0, paint(48, south=161))
    found = _detail(cfg, grey, tmp_path, "grey")
    assert ["concreteShapes", 161] in [f[:2] for f in found["outside_finish"]]
    assert found["outside_bare_concrete_pct"] > 20          # the other walls are concrete painted 48, the south one grey
    # screens in front of the grey wall leave it in view, at a corner, on the diagonal or broken (#72); a plate hides it
    for shape, rot, hides in (("industrialFenceBottomBrokenLeft", 0, False), ("railingCorner", 0, False),
                              ("railingDiagonal", 0, False), ("railing", 24, False), ("plateDiagonalHalfLeft", 0, True)):
        grey.fill(1, 1, 0, 12, 4, 0, "steelShapes:" + shape, rot)
        bare = _detail(cfg, grey, tmp_path, f"{shape}{rot}")["outside_bare_concrete_pct"]
        assert (bare < found["outside_bare_concrete_pct"]) == hides, (shape, bare)
        grey.clear(1, 1, 0, 12, 4, 0)


def test_design_names_a_bare_concrete_outside(kit):
    cfg = kit[0]
    from sdtdkit.poi import catalog
    from sdtdkit.poi.design import _detail_findings
    band = catalog.bare_concrete_band(cfg, "residential")
    assert band and band["median"] < 10 and band["p90"] < 40   # vanilla houses are not built of bare concrete
    grey = dict(structure_cells=5000, outside_bare_concrete_pct=85.0,
                outside_finish=[["concreteShapes", 161, 60.0], ["concreteShapes", 76, 25.0]])
    found = {f["check"]: f for f in _detail_findings(cfg, grey, {}, 3, {"Tags": "residential"}, {})}
    assert "poi schemes residential" in found["bare-concrete-outside"]["message"]
    assert "161 Concrete_grey" in found["bare-concrete-outside"]["message"]
    fine = dict(grey, outside_bare_concrete_pct=5.0)
    assert not _detail_findings(cfg, fine, {}, 3, {"Tags": "residential"}, {})
    picked = catalog.schemes(cfg, "residential", material="wood", limit=5)
    assert len(picked["schemes"]) == 5 and all("woodShapes" in " ".join(r["walls"][:2]) for r in picked["schemes"])


def test_broken_wall_keeps_the_walls_material_and_paint(kit):
    cfg, Builder, paint, d, s = kit
    import random
    import furnish as f
    for wall, family in (("woodShapes:cube", "woodHalfDestroyed"), ("brickShapes:cube", "concreteHalfDestroyed")):
        b = Builder(12, 6, 6)
        b.fill(0, 0, 0, 11, 0, 5, "concreteShapes:cube")
        b.fill(0, 1, 3, 11, 4, 3, wall, 0, paint(21))
        f.broken_wall(b, random.Random(1), "x", 3, 5, 6, 1, h=2)
        pieces = [(x, y) for x in range(12) for y in range(1, 5) if "Destroyed" in b.name(x, y, 3)]
        assert pieces and all(b.name(x, y, 3).startswith(family) for x, y in pieces)
        assert all(int(b.textures[3, y, x]) == paint(21) for x, y in pieces)


def test_pack_flags_outsides_that_look_alike(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import catalog, pack
    assert catalog.overlap({"paint 76": 0.6, "paint 151": 0.4}, {"paint 76": 0.5, "brickShapes unpainted": 0.5}) == 0.5

    def build(name, wall, tex):
        b = _box(Builder, paint, wall=wall)
        for y in range(1, 5):                                 # the slab's edge is the walls' bottom course
            for x in range(1, 13):
                for z in range(1, 11):
                    if x in (1, 12) or z in (1, 10):
                        b.put(x, y, z, wall, 0, tex)
        b.props[-1] = ("Tags", "commercial")
        b.save(str(tmp_path / name))
        return str(tmp_path / name)
    same = [build(f"grey{i}", "concreteShapes:cube", paint(76)) for i in range(8)]   # four alike is within vanilla
    res = pack.compare(cfg, same)
    found = {f["check"]: f for f in res["findings"]}
    assert res["walls_in_common_pct"]["median"] == 100 and set(found) == {"pack-looks-alike", "pack-shared-finish"}
    assert found["pack-shared-finish"]["finish"] == "bare concrete" and len(found["pack-shared-finish"]["pois"]) == 8
    assert found["pack-looks-alike"]["pairs"] and res["pois"][0]["walls"][0].startswith("concreteShapes paint 76")
    mixed = [build("siding", "woodShapes:cube", paint(21)), build("brick", "brickShapes:cube", paint(65)),
             build("stucco", "concreteShapes:cube", paint(46)), build("metal", "corrugatedMetalShapes:cube", 0)]
    res = pack.compare(cfg, mixed)
    assert res["walls_in_common_pct"]["max"] == 0 and res["findings"] == []


def test_outside_look_counts_what_each_face_shows(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import catalog
    from sdtdkit.poi.analyze import _gamedata

    def scheme(b, name):
        b.save(str(tmp_path / name))
        sc = catalog.Scan(tmp_path / name, catalog.Names(_gamedata(cfg), catalog.load_shapes()))
        return catalog._scheme(sc, sc.roles(), name, min_faces=catalog.MIN_WALL_FACES)
    many = _box(Builder, paint)                               # twenty wall paints: identical copies are still identical
    for i, (x, y) in enumerate((x, y) for y in range(2, 5) for x in range(2, 12)):
        many.put(x, y, 1, "woodShapes:cube", 0, paint(48, south=(19, 20, 21, 22, 23, 25, 35, 38, 45, 46, 64, 65, 68, 84, 85, 86, 96, 100, 125, 150)[i % 20]))
    a = scheme(many, "many_a")
    assert catalog.overlap(catalog.look(a), catalog.look(scheme(many, "many_b"))) > 0.99
    raw = scheme(_box(Builder, paint, wall="concreteShapes:cube"), "raw")
    raw_l = catalog.look(raw)                                 # _box paints walls 48: repaint them unpainted
    plain = _box(Builder, paint, wall="concreteShapes:cube")
    painted = _box(Builder, paint, wall="concreteShapes:cube")
    for y in range(1, 5):
        for x in range(1, 13):
            for z in range(1, 11):
                if x in (1, 12) or z in (1, 10):
                    plain.put(x, y, z, "concreteShapes:cube", 0, 0)
                    painted.put(x, y, z, "concreteShapes:cube", 0, paint(2))    # paint 2 Concrete is that same texture
    assert raw_l and catalog.overlap(catalog.look(scheme(plain, "plain")), catalog.look(scheme(painted, "painted"))) > 0.99
    small = Builder(10, 6, 10)                                # a 10x10 concrete kiosk is still graded
    small.fill(0, 0, 0, 9, 0, 9, "terrDirt")
    small.fill(1, 1, 1, 8, 1, 8, "concreteShapes:cube")
    for y in range(2, 4):
        for x in range(1, 9):
            for z in range(1, 9):
                if x in (1, 8) or z in (1, 8):
                    small.put(x, y, z, "concreteShapes:cube")
    small.fill(1, 4, 1, 8, 4, 8, "concreteShapes:cube")
    small.save(str(tmp_path / "kiosk"))
    assert catalog.detail(cfg, tmp_path / "kiosk")["outside_bare_concrete_pct"] == 100
    roof = _box(Builder, paint)                               # a ridge draws its slopes from its west and east slots
    for x in range(1, 13):
        for z in range(1, 11):
            roof.put(x, 6, z, "woodShapes:wedgeTipFull", 0, paint(west=66, east=66))
    assert scheme(roof, "ridge")["roof"] == ["woodShapes", 66]


def test_pack_draws_from_all_vanilla_when_a_theme_is_small(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import pack
    small = len(__import__("sdtdkit.poi.catalog", fromlist=["x"]).vanilla(cfg)["themes"]["oldwest"]["schemes"])
    (tmp_path / "west").mkdir()
    for i in range(small + 1):                                # more oldwest POIs than vanilla has
        b = _box(Builder, paint, wall="concreteShapes:cube")
        b.props[-1] = ("Tags", "oldwest")
        b.save(str(tmp_path / "west" / f"w{i}"))
    res = pack.compare(cfg, [str(tmp_path / "west")])         # a folder of prefabs
    assert len(res["pois"]) == small + 1 and {f["check"] for f in res["findings"]} == {"pack-looks-alike", "pack-shared-finish"}


def test_broken_wall_keeps_each_sides_paint(kit):
    cfg, Builder, paint, d, s = kit
    import random
    import furnish as f
    b = Builder(12, 6, 6)
    b.fill(0, 0, 0, 11, 0, 5, "concreteShapes:cube")
    b.fill(0, 1, 3, 11, 4, 3, "woodShapes:cube", 0, paint(21, north=50))       # siding south, drywall north
    f.broken_wall(b, random.Random(1), "x", 3, 5, 6, 1, h=2)
    pieces = [(x, y) for x in range(12) for y in range(1, 5) if "Destroyed" in b.name(x, y, 3)]
    assert pieces
    for x, y in pieces:
        side = f._slot_facing(b.rot(x, y, 3))
        word = int(b.textures[3, y, x])
        assert (word >> 8 * side["north"]) & 0xFF == 50 and (word >> 8 * side["south"]) & 0xFF == 21


def test_outside_reads_shape_textures_and_any_concrete_block(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import catalog, pack

    def walls(name, wall, tags="commercial"):
        b = _box(Builder, paint, wall=wall)
        for y in range(1, 5):
            for x in range(1, 13):
                for z in range(1, 11):
                    if x in (1, 12) or z in (1, 10):
                        b.put(x, y, z, wall, 0, 0)
        b.props[-1] = ("Tags", tags)
        b.save(str(tmp_path / name))
        return str(tmp_path / name)
    assert catalog.detail(cfg, Path(walls("trap", "looseConcreteTrapCube")))["outside_bare_concrete_pct"] == 100
    cube, logs = walls("cube", "woodShapes:cube"), walls("logs", "woodShapes:logsWall02")
    res = pack.compare(cfg, [cube, logs])                     # two POIs are a pack; a log wall is not a plank wall
    assert res["walls_in_common_pct"]["max"] < 100
    trio = [walls(f"g{i}", "concreteShapes:cube", t) for i, t in enumerate(("commercial", "countrytown", "industrial"))]
    assert pack.compare(cfg, trio) == pack.compare(cfg, trio[::-1])


def test_settling_wreckage_keeps_each_sides_paint(kit):
    cfg, Builder, paint, d, s = kit
    import random
    import furnish as f
    b = Builder(12, 6, 6)
    b.fill(0, 0, 0, 11, 0, 5, "concreteShapes:cube")
    b.fill(0, 1, 3, 11, 4, 3, "woodShapes:cube", 0, paint(21, north=50))
    f.broken_wall(b, random.Random(5), "x", 3, 5, 6, 1, h=2)
    f.settle_wreckage(b)
    for x, y in [(x, y) for x in range(12) for y in range(1, 5) if "Destroyed" in b.name(x, y, 3)]:
        side, word = f._slot_facing(b.rot(x, y, 3)), int(b.textures[3, y, x])
        assert (word >> 8 * side["north"]) & 0xFF == 50 and (word >> 8 * side["south"]) & 0xFF == 21


def test_unknown_paint_shows_the_blocks_own_texture(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import catalog
    b = _box(Builder, paint, wall="concreteShapes:cube")
    for y in range(1, 5):
        for x in range(1, 13):
            for z in range(1, 11):
                if x in (1, 12) or z in (1, 10):
                    b.put(x, y, z, "concreteShapes:cube", 0, paint(14))   # no paint 14 in painting.xml
    assert 14 not in catalog.paint_textures()
    b.save(str(tmp_path / "old_paint"))
    assert catalog.detail(cfg, tmp_path / "old_paint")["outside_bare_concrete_pct"] == 100


def test_glass_shows_its_own_texture_whatever_its_paint(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import pack
    fronts = []
    for name, p in (("glass_a", 21), ("glass_b", 76)):
        b = _box(Builder, paint)
        for y in range(2, 5):
            for x in range(2, 12):
                b.put(x, y, 1, "glassBusinessBlock", 0, paint(p))
        b.save(str(tmp_path / name))
        fronts.append(str(tmp_path / name))
    res = pack.compare(cfg, fronts)
    assert res["walls_in_common_pct"]["max"] == 100 and all(p["bare_concrete_pct"] == 0 for p in res["pois"])


def test_pack_reads_every_grey_as_the_same_concrete(kit, tmp_path):
    cfg, Builder, paint, d, s = kit
    from sdtdkit.poi import pack
    greys = []
    for p in (2, 76, 162):
        b = _box(Builder, paint, wall="concreteShapes:cube")
        for y in range(1, 5):
            for x in range(1, 13):
                for z in range(1, 11):
                    if x in (1, 12) or z in (1, 10):
                        b.put(x, y, z, "concreteShapes:cube", 0, paint(p))
        b.save(str(tmp_path / f"grey{p}"))
        greys.append(str(tmp_path / f"grey{p}"))
    res = pack.compare(cfg, greys)
    assert res["walls_in_common_pct"]["median"] == 100 and "pack-looks-alike" in {f["check"] for f in res["findings"]}
