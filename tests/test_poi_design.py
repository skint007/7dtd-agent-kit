"""POI design checks and the furnishing helpers, on tiny prefabs built in a temp folder. Needs a configured game
install (block definitions); skipped without one."""

import random
import re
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
    import furnish
    from prefab_builder import Builder, paint
    return cfg, Builder, paint, furnish


def _room(Builder, paint, sx=16, sz=16, sy=10):
    b = Builder(sx, sy, sz)
    b.props = [("PrefabSize", f"{sx}, {sy}, {sz}"), ("YOffset", "0"), ("DifficultyTier", "3")]
    b.fill(0, 0, 0, sx - 1, 0, sz - 1, "concreteShapes:cube", 0, paint(2))
    for x in range(sx):
        for z in (0, sz - 1):
            b.fill(x, 1, z, x, 4, z, "concreteShapes:cube", 0, paint(2))
    for z in range(sz):
        for x in (0, sx - 1):
            b.fill(x, 1, z, x, 4, z, "concreteShapes:cube", 0, paint(2))
    b.mark_inside(1, 1, 1, sx - 2, 4, sz - 2)
    return b


def _findings(cfg, b, tmp_path, name):
    from sdtdkit.poi.design import measure
    base = tmp_path / name
    b.save(str(base))
    return {f["check"]: f for f in measure(cfg, Path(base))["findings"]}


def test_chairs_beside_desks_are_flagged_and_desk_helper_seats_them(kit, tmp_path):
    cfg, Builder, paint, f = kit
    b = _room(Builder, paint)
    for z in (3, 6, 9):                                   # chair at the desk's end, as the first library had them
        b.put(5, 1, z, "cntDeskMetalGreyRandomLootHelper", 2)    # covers x 5..6
        b.put(4, 1, z + 1, "officeChair01Black", 2)
    assert "chair-beside-desk" in _findings(cfg, b, tmp_path, "bad")
    b = _room(Builder, paint)
    rng = random.Random(1)
    for z in (3, 6, 9):
        f.desk(b, rng, 5, 1, z, "north")
    assert "chair-beside-desk" not in _findings(cfg, b, tmp_path, "good")


def test_stair_top_jump_and_hollow_notch(kit, tmp_path):
    cfg, Builder, paint, f = kit
    b = _room(Builder, paint)
    for i in range(6):                                     # hollow stairs on cubes, landing one block too high
        b.put(4, 1 + i, 3 + i, "concreteShapes:stairsHollow", 2)
        for y in range(1, 1 + i):
            b.put(4, y, 3 + i, "concreteShapes:cube")
    b.fill(4, 7, 9, 4, 7, 10, "concreteShapes:cube")      # the landing's top is two above the top step's
    got = _findings(cfg, b, tmp_path, "bad")
    assert "stair-top-needs-jump" in got and "hollow-stair-on-cube" in got
    b = _room(Builder, paint)
    landing = f.stair_flight(b, 4, 1, 3, "north", steps=4, width=2, rail="right")
    b.fill(landing[0] - 1, 1, landing[2], landing[0] + 1, landing[1], landing[2] + 1, "concreteShapes:cube")
    got = _findings(cfg, b, tmp_path, "good")
    assert "stair-top-needs-jump" not in got and "hollow-stair-on-cube" not in got


def test_false_floor_must_leave_a_way_round(kit, tmp_path):
    cfg, Builder, paint, f = kit

    def corridor(trap_x):
        b = _room(Builder, paint, sx=7, sz=14)
        for x in trap_x:
            for z in range(4, 10):
                b.put(x, 0, z, "looseConcreteTrapCube")
        return b
    assert "false-floor-unavoidable" in _findings(cfg, corridor(range(1, 6)), tmp_path, "wall_to_wall")
    assert "false-floor-unavoidable" not in _findings(cfg, corridor(range(2, 6)), tmp_path, "ledge")
    b = corridor(range(2, 6))
    assert (1, 1, 12) in f.walk(b, (1, 1, 2), traps="avoid")


def test_snapped_fire_escape_goes_down_not_up(kit, tmp_path):
    cfg, Builder, paint, f = kit
    b = Builder(8, 16, 20)
    b.fill(0, 0, 0, 7, 0, 19, "concreteShapes:cube")
    b.fill(0, 1, 0, 0, 14, 19, "brickShapes:cube")         # the wall the escape hangs on
    land = f.thin_flight(b, 1, 1, 2, "north", 5)            # ground -> platform
    f.platform(b, 1, 2, land[2], land[2] + 2, land[1], open_edges=[(1, land[2], "south"), (1, land[2] + 2, "north")])
    top = f.thin_flight(b, 1, land[1], land[2] + 3, "north", 5, broken=(0, 1))
    b.fill(1, top[1] - 1, top[2], 2, top[1] - 1, top[2] + 1, "concreteShapes:cube")
    up = f.walk(b, (3, 1, 1))
    assert (1, land[1], land[2] + 1) in up                  # the first flight climbs to the platform
    assert (1, top[1], top[2]) not in up                    # the snapped one can't be climbed
    down = f.walk(b, (1, top[1], top[2]))
    assert (1, land[1], land[2] + 1) in down                # but you can drop down it


def test_banded_paint_on_columns_is_flagged(kit, tmp_path):
    cfg, Builder, paint, f = kit

    def porch(col_paint):
        b = _room(Builder, paint)
        for x in (4, 8, 12):                              # free-standing columns 3 tall in the room
            b.fill(x, 1, 7, x, 3, 7, "concreteShapes:cube", 0, paint(col_paint))
        for x in range(1, 15):                            # a trim band along the north wall is fine
            b.set_paint(x, 2, 15, south=94)
        return b
    assert "banded-paint-on-column" in _findings(cfg, porch(94), tmp_path, "trim")
    assert "banded-paint-on-column" not in _findings(cfg, porch(76), tmp_path, "plain")


def test_gated_door_wiring_and_walk(kit, tmp_path):
    cfg, Builder, paint, f = kit
    from sdtdkit.poi.design import _Grid, _gates, _trigger_records
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube")      # wall across the room, door in it
    b.clear(7, 1, 8, 7, 2, 8)
    b.put(7, 1, 8, "commercialDoorV4Oak", 0)
    b.fill(10, 1, 1, 10, 4, 7, "concreteShapes:cube")     # a side office (x 11..14) in the south half
    b.clear(10, 1, 4, 10, 2, 4)
    b.put(10, 1, 4, "interiorDoorOldBrown", 1)
    b.put(2, 1, 2, "questRallyMarker", 0)
    with pytest.raises(ValueError):                       # open air behind the rack
        f.gated_door(b, (7, 1, 8), (12, 2, 3), "north", 3)
    f.gated_door(b, (7, 1, 8), (14, 2, 3), "east", 3)
    start, inner = (2, 1, 2), (7, 1, 12)
    assert inner in f.walk(b, start, gates={(7, 1, 8): (14, 2, 3)})
    office = lambda c: c[0] >= 11 and c[2] <= 7
    assert inner not in f.walk(b, start, gates={(7, 1, 8): (14, 2, 3)}, off_limits=office)
    base = tmp_path / "gate"
    b.save(str(base))
    g = _Grid(cfg, base)
    recs = _trigger_records(g)
    assert recs[(14, 2, 3)]["unlock"] and recs[(7, 1, 8)]["by"] == [3]
    stats, findings, gates = _gates(g, recs)
    assert stats["gated_doors"] == 1 and not findings
    b.trigger(14, 2, 3, fires=(9,), unlock=True)          # rewire the rack to a channel nobody hears
    b.save(str(base))
    g = _Grid(cfg, base)
    assert "trigger-unwired" in {x["check"] for x in _gates(g, _trigger_records(g))[1]}


def test_platform_rails_stand_on_the_outside(kit):
    cfg, Builder, paint, f = kit
    import shapes
    b = _room(Builder, paint, sx=16, sz=16, sy=12)
    # two wide against the west wall (x 1..2), six long, the wall side and the south end of column 1 open
    missing = f.platform(b, 1, 2, 4, 9, 6, open_edges=[(1, z, "west") for z in range(4, 10)] + [(1, 4, "south")])
    assert missing == []
    for z in range(5, 9):
        assert b.name(1, 6, z) == f.WALK                                  # nothing between the two columns
        assert b.name(2, 6, z) == f.WALK_SINGLE and shapes.edges(b.name(2, 6, z), b.rot(2, 6, z)) == {"east"}
    assert shapes.edges(b.name(2, 6, 4), b.rot(2, 6, 4)) == {"east", "south"}
    assert shapes.edges(b.name(2, 6, 9), b.rot(2, 6, 9)) == {"east", "north"}
    assert shapes.edges(b.name(1, 6, 9), b.rot(1, 6, 9)) == {"north"}
    for x in (1, 2):                                                       # no rail anywhere between two plates
        for z in range(4, 10):
            for side in shapes.edges(b.name(x, 6, z), b.rot(x, 6, z)):
                dx, dz = f.STEP[side]
                assert not b.name(x + dx, 6, z + dz).startswith("corrugatedMetalShapes:catwalk")
    # one wide: both long edges railed with the two-rail piece, the dead end closed with a rail-only block beyond it
    c = _room(Builder, paint, sx=16, sz=16, sy=12)
    assert f.platform(c, 6, 6, 4, 8, 6, open_edges=[(6, 4, "south")]) == []
    assert c.name(6, 6, 6) == f.WALK_RAIL and shapes.edges(c.name(6, 6, 6), c.rot(6, 6, 6)) == {"east", "west"}
    assert len(shapes.edges(c.name(6, 6, 8), c.rot(6, 6, 8))) == 2
    beyond = [(dx, dz) for dx, dz in ((1, 0), (-1, 0), (0, 1)) if c.name(6 + dx, 6, 8 + dz) == f.RAIL_ONLY]
    assert len(beyond) == 1
    dx, dz = beyond[0]
    assert shapes.edges(f.RAIL_ONLY, c.rot(6 + dx, 6, 8 + dz)) == {f.OPPOSITE[{(1, 0): "east", (-1, 0): "west", (0, 1): "north"}[beyond[0]]]}


def test_walkthrough_mistakes_are_flagged(kit, tmp_path):
    cfg, Builder, paint, f = kit
    b = _room(Builder, paint, sx=16, sz=16, sy=12)
    for z in range(4, 9):                                  # the first library's fire escape: two-rail plates on the outside
        b.put(1, 6, z, f.WALK)
        b.put(2, 6, z, f.WALK_RAIL, 3)
    b.fill(8, 1, 8, 8, 3, 12, "brickShapes:cube")          # a wall with a chunk facing the wrong way at each end
    for z, turn in ((7, 0), (13, 2)):
        import shapes
        good = shapes.rot_toward("brickDestroyed03", "north" if z == 7 else "south", "bottom")
        for y in (1, 2):
            b.put(8, y, z, "brickShapes:brickDestroyed03", (good + 2) % 4)
    f.stair_flight(b, 12, 1, 3, "north", steps=3)
    b.put(12, 2, 3, "rubbishDecor03", 0)                   # rubbish on the first step
    b.put(5, 1, 0, "air")
    b.put(5, 2, 0, "air")
    b.put(5, 1, 0, "interiorDoorOldBrown", 0)
    import fronts
    turn = fronts.rot_back_to("signBulletinBoard01", "south")
    # a two-wide board with its second half across the door, whichever way that half extends
    x = next(x for x in (4, 6) if (5, 2, 1) in f.covered_cells(b, x, 2, 1, "signBulletinBoard01", turn))
    b.put(x, 2, 1, "signBulletinBoard01", turn)
    b.put(12, 4, 6, "rubblePileBricksSmall")                # landing above the top step
    found = _findings(cfg, b, tmp_path, "mistakes")
    assert (12, 4, 6) in found["debris-on-stairs"]["cells"]
    assert {"rail-across-walkway", "wreck-facing-away", "debris-on-stairs", "hanging-over-door"} <= set(found)
    assert len(found["rail-across-walkway"]["cells"]) == 5
    good = _room(Builder, paint, sx=16, sz=16, sy=12)
    f.platform(good, 1, 2, 4, 8, 6, open_edges=[(1, z, "west") for z in range(4, 9)])
    good.fill(8, 1, 8, 8, 3, 12, "brickShapes:cube")
    for z in (7, 13):
        for y in (1, 2):
            f.put_wreck(good, 8, y, z, "brickShapes:brickDestroyed03")
    good.clear(5, 1, 0, 5, 2, 0)
    good.put(5, 1, 0, "interiorDoorOldBrown")
    good.put(5, 2, 1, "signExitFrameMount", fronts.rot_back_to("signExitFrameMount", "south"))
    clean = _findings(cfg, good, tmp_path, "fixed")
    assert not {"rail-across-walkway", "wreck-facing-away", "debris-on-stairs", "hanging-over-door"} & set(clean)


def test_loot_volume_and_sleeper_triggers(kit, tmp_path):
    cfg, Builder, paint, f = kit
    from sdtdkit.poi.analyze import xml_props
    from sdtdkit.poi.design import _loot_volume
    b = _room(Builder, paint)
    b.sleeper_volume(1, 1, 1, 14, 4, 6, "GroupGenericZombie", 1, 1, trigger="active", label="corridor")
    b.sleeper_volume(1, 1, 8, 14, 4, 14, "GroupZomBadass", 2, 2, trigger="trigger", triggered_by=(3,), boss=True)
    b.trigger_volume(6, 1, 8, 8, 3, 8, fires=(3,))
    base = tmp_path / "volumes"
    b.save(str(base))
    props = xml_props(base)
    assert props["SleeperVolumeFlags"] == "0,3" and props["SleeperVolumeTriggeredBy"].split("#") == [" ", "3"]
    assert props["TriggerVolumeStart"] == "6, 1, 8" and props["TriggerVolumeSize"] == "3, 3, 1" and props["TriggerVolumeTriggers"] == "3"
    loot = dict(at=(7, 1, 12), extent=dict(x=(1, 14), z=(8, 14), y=(1, 3)))
    tight = _loot_volume(props, loot)
    assert tight["wakes"] == "trigger" and tight["fired_by_channel"] and tight["outside_room_pct"] == 0
    wide = Builder(16, 10, 16)
    wide.sleeper_volume(1, 1, 1, 14, 4, 14, "GroupZomBadass", 2, 2, trigger="attack")
    wide.save(str(tmp_path / "wide"))
    spill = _loot_volume(xml_props(tmp_path / "wide"), loot)
    assert spill["wakes"] == "attack" and spill["outside_room_pct"] == 43          # rows z 1..6 of 14 lie before the room
    assert _loot_volume(props, dict(loot, at=(7, 8, 12)))["volume"] is None


def test_tidy_only_removes_and_turns(kit, tmp_path):
    cfg, Builder, paint, f = kit
    import fronts
    b = _room(Builder, paint, sx=16, sz=16, sy=12)
    f.stair_flight(b, 12, 1, 3, "north", steps=3)
    b.put(12, 2, 3, "rubbishDecor03", 0)                   # on a step
    b.put(12, 1, 2, "newspaperDecor01", 0)                 # at the foot of the flight
    b.put(6, 1, 9, "garbage_decor1", 0)                    # in the open: stays
    b.put(5, 1, 0, "air")
    b.put(5, 2, 0, "air")
    b.put(5, 1, 0, "interiorDoorOldBrown", 0)
    turn = fronts.rot_back_to("signBulletinBoard01", "south")
    x = next(x for x in (4, 6) if (5, 2, 1) in f.covered_cells(b, x, 2, 1, "signBulletinBoard01", turn))
    b.put(x, 2, 1, "signBulletinBoard01", turn)            # one half across the door
    b.put(10, 2, 1, "pictureSmallRandomHelper", fronts.rot_back_to("pictureSmallRandomHelper", "south"))   # on wall: stays
    b.fill(8, 1, 8, 8, 3, 12, "brickShapes:cube")
    import shapes
    wrong = (shapes.rot_toward("brickDestroyed03", "north", "bottom") + 2) % 4
    b.put(8, 1, 7, "brickShapes:brickDestroyed03", wrong, paint(64))
    before = int((b.blocks != 0).sum())
    done = f.tidy(b)
    assert sorted(done["junk_off_steps"]) == [(12, 1, 2), (12, 2, 3)] and done["hangings_removed"] == [(x, 2, 1)]
    assert done["wreckage_turned"] == 1 and b.rot(8, 1, 7) != wrong and int(b.textures[7, 1, 8]) == paint(64)
    assert b.name(6, 1, 9) == "garbage_decor1" and b.name(10, 2, 1) == "pictureSmallRandomHelper"
    assert int((b.blocks != 0).sum()) == before - 3        # two pieces of junk and the board: nothing else left
    assert f.tidy(b) == {"junk_off_steps": [], "hangings_removed": [], "hangings_moved": [], "doors_cleared": [],
                         "wreckage_turned": 0}
    found = _findings(cfg, b, tmp_path, "tidied")
    assert not {"wreck-facing-away", "debris-on-stairs", "hanging-over-door"} & set(found)


def test_put_is_all_or_nothing(kit):
    cfg, Builder, paint, f = kit
    import fronts
    b = _room(Builder, paint)
    turn = fronts.rot_back_to("signBulletinBoard01", "south")
    cells = f.covered_cells(b, 1, 2, 1, "signBulletinBoard01", turn)
    x = 1 if (0, 2, 1) in cells else 14                    # the corner where its second half lands in the side wall
    before = b.blocks.copy()
    with pytest.raises(ValueError):
        b.put(x, 2, 1, "signBulletinBoard01", turn)
    assert (b.blocks == before).all() and b.is_air(x, 2, 1) and not b.children_of.get((x, 2, 1))
    b.put(5, 2, 1, "signBulletinBoard01", turn)             # where it fits: both halves taken
    assert len(b.children_of[(5, 2, 1)]) == 1 and b.name(*b.children_of[(5, 2, 1)][0]) == "child"
    b.put(5, 2, 1, "signBulletinBoard02", turn)             # replacing it in place reuses its own second cell
    assert b.name(5, 2, 1) == "signBulletinBoard02" and len(b.children_of[(5, 2, 1)]) == 1
    with pytest.raises(ValueError):
        b.put(5, 9, 1, "interiorDoorOldBrown", 0)           # a two-high door under the prefab's top edge
    assert b.is_air(5, 9, 1)


def test_stair_openings_doors_and_pictures(kit, tmp_path):
    cfg, Builder, paint, f = kit
    import fronts
    import shapes
    b = _room(Builder, paint, sx=16, sz=16, sy=12)
    b.fill(1, 5, 1, 14, 5, 14, "concreteShapes:cube")      # an upper floor
    f.stair_flight(b, 6, 1, 3, "north", steps=5, width=2)  # climbs to it, cutting a hole in the slab
    hole = [(x, z) for x in range(1, 15) for z in range(1, 15) if b.is_air(x, 5, z)]
    assert hole and all(b.is_air(x, 6, z) for x, z in hole)
    rails = 0
    for x, z in hole:                                      # every edge of the hole that has floor beyond it is railed
        for side, (dx, dz) in f.STEP.items():
            n = (x + dx, z + dz)
            if n in hole or not f.solid(b, n[0], 5, n[1]):
                continue
            if f.is_step(b.name(n[0], 5, n[1])):           # the top step: the one way in
                assert b.is_air(n[0], 6, n[1])
                continue
            assert f.OPPOSITE[side] in shapes.edges(b.name(n[0], 6, n[1]), b.rot(n[0], 6, n[1])), (x, z, side)
            rails += 1
    assert rails >= 6
    assert "stair-opening-part-railed" not in _findings(cfg, b, tmp_path, "railed")
    edge = next((x + dx, z + dz) for x, z in hole for dx, dz in f.STEP.values() if "RailOnly" in b.name(x + dx, 6, z + dz))
    b.put(edge[0], 6, edge[1], "air")                      # take one rail away: now it stops part way round
    assert "stair-opening-part-railed" in _findings(cfg, b, tmp_path, "gap")

    c = _room(Builder, paint)
    for y in (2, 3):
        c.put(8, y, 0, "woodShapes:window01", 0)           # a window in the south wall
    assert not f.hang(c, 7, 2, 1, "pictureSmallRandomHelper", "south")     # hard against its frame
    assert not f.hang(c, 9, 2, 1, "pictureSmallRandomHelper", "south")
    assert f.hang(c, 4, 2, 1, "pictureSmallRandomHelper", "south")
    c.put(9, 2, 1, "pictureSmallRandomHelper", fronts.rot_back_to("pictureSmallRandomHelper", "south"))   # as a script would
    c.put(13, 1, 0, "air")
    c.put(13, 2, 0, "air")
    c.put(13, 1, 0, "interiorDoorOldBrown", 0)
    assert not f.hang(c, 11, 2, 1, "pictureSmallRandomHelper", "south")    # one cell of wall from the door: too near
    c.put(13, 1, 1, "cntFileCabinetTallBrownRandomLootHelper", fronts.rot_back_to("cntFileCabinetTallBrownRandomLootHelper", "south"))
    assert [d for d, _ in f.blocked_doors(c)] == [(13, 1, 0)]
    found = _findings(cfg, c, tmp_path, "parked")
    assert "door-blocked" in found and found["door-blocked"]["cells"] == [(13, 1, 0)]
    done = f.tidy(c)
    assert done["doors_cleared"][0][0] == (13, 1, 1) and c.is_air(13, 1, 1) and f.blocked_doors(c) == []
    assert [old for old, _new in done["hangings_moved"]] == [(9, 2, 1)]
    new = done["hangings_moved"][0][1]
    assert c.name(*new) == "pictureSmallRandomHelper" and abs(new[0] - 8) >= 2 and abs(new[0] - 12) >= 2
    assert "door-blocked" not in _findings(cfg, c, tmp_path, "cleared")


def test_tier1_house_walk(kit, tmp_path):
    """What a player found walking a scripted tier 1 house: pictures over shelves and off a half wall, window
    strips half way up under the crown, a closet sunk into the floor, nothing to search in the rooms."""
    cfg, Builder, paint, f = kit
    import details as d
    b = _room(Builder, paint)
    for y in (1, 2, 3):                                    # a half-thick partition, flush on its west side
        for z in range(1, 6):
            d.put_toward(b, 8, y, z, "woodShapes:cubeHalf", "west")
    d.put_toward(b, 4, 2, 15, "woodShapes:cubeHalfBookshelfDouble", "north")      # shelves built into the north wall
    assert not f.hang(b, 9, 2, 3, "pictureSmallRandomHelper", "west")             # the hollow side
    assert f.hang(b, 7, 2, 3, "pictureSmallRandomHelper", "east")                 # the flush side
    assert not f.hang(b, 4, 2, 14, "pictureSmallRandomHelper", "north")           # across the shelves
    import fronts
    b.put(9, 2, 2, "pictureSmallRandomHelper", fronts.rot_back_to("pictureSmallRandomHelper", "west"))   # as a script did
    b.put(4, 2, 14, "pictureSmallRandomHelper", fronts.rot_back_to("pictureSmallRandomHelper", "north"))
    with pytest.raises(ValueError, match="stand on the floor"):
        f.back_to(b, 14, 1, 10, "cntModularClosetRandomLootHelper", "east")
    with pytest.raises(ValueError, match="in the open"):                          # one cell up, but out in the room
        f.back_to(b, 14, 2, 10, "cntModularClosetRandomLootHelper", "east")
    for y in (1, 2, 3):
        for z in (9, 11):
            b.put(14, y, z, "woodShapes:cube", 0)                                 # a recess for it
    f.back_to(b, 14, 2, 10, "cntModularClosetRandomLootHelper", "east")
    b.put(14, 1, 13, "cntModularClosetRandomLootHelper", fronts.rot_back_to("cntModularClosetRandomLootHelper", "east"))
    found = _findings(cfg, b, tmp_path, "walk")
    assert sorted(found["hanging-off-wall"]["cells"]) == [(4, 2, 14), (9, 2, 2)]
    assert found["prop-on-floor"]["cells"] == [(14, 1, 13)]
    assert found["closet-in-the-open"]["cells"] == [(14, 1, 13)]                  # not the one in its recess
    assert sorted(f.tidy(b)["hangings_removed"]) == [(4, 2, 14), (9, 2, 2)]

    c = _room(Builder, paint, sy=6)
    c.fill(0, 4, 0, 15, 4, 15, "concreteShapes:cube")                             # the ceiling
    for x in (6, 7, 11):
        for y in (2, 3):
            c.put(x, y, 0, "woodShapes:window01", 0)                              # two windows up to the ceiling
    d.crown(c, 1, 14, 1, 14, 3)
    c.put(12, 3, 1, "cntCupboardCabinetOldTopLootHelper", 0)                      # a cupboard beside the second one
    assert not f.hang(c, 12, 2, 1, "pictureSmallRandomHelper", "south")           # no picture in the gap under it
    done = d.window_trim(c, (6, 2, 0), (7, 3, 0), "north")
    assert {(5, 2, 1), (5, 3, 1), (8, 2, 1), (8, 3, 1)} <= set(done)              # both strips whole, through the crown
    assert all(c.name(x, 3, 1).endswith(":windowTrim") for x in (5, 8))
    done = d.window_trim(c, (11, 2, 0), (11, 3, 0), "north")
    assert (10, 3, 1) in done and (12, 2, 1) not in done                          # no half strip under the cupboard
    assert "window-frame-cut-short" not in _findings(cfg, c, tmp_path, "frames")
    c.put(5, 3, 1, "air")                                                         # a strip's top half missing: a second
    assert d.window_trim(c, (6, 2, 0), (7, 3, 0), "north") == [(5, 3, 1)]         # pass adds just that cell
    c.put(12, 2, 1, c.name(10, 2, 1), c.rot(10, 2, 1))                            # half a strip put in by hand
    assert _findings(cfg, c, tmp_path, "frames")["window-frame-cut-short"]["cells"] == [(12, 3, 1)]

    e = _room(Builder, paint)
    for y in (1, 2):
        e.put(8, y, 0, "air")
    e.put(8, 1, 0, "interiorDoorOldBrown", 0)
    f.dress_room(e, random.Random(3), 1, 14, 1, 14, 1, loot_rate=0.5)             # far more than a room gets
    loose = [(x, z) for x in range(1, 15) for z in range(1, 15) if e.name(x, 1, z) in f.LOOSE_LOOT]
    assert len(loose) >= 20 and (8, 1) not in loose                               # never in front of the door
    assert (8, 1, 1) in f.walk(e, (8, 1, 14))                                     # and the door can still be reached


def test_rooms_all_one_size_are_flagged():
    from sdtdkit.poi.design import SAME_ROOM_MAX_PCT, _room_sizes

    def room(w, d, floor=None):
        return dict(x=(0, w - 1), z=(0, d - 1), floor=floor or w * d)

    grid = _room_sizes([room(8, 8) for _ in range(6)] + [room(8, 8, 40)])
    assert grid["share"] == 100 and grid["size"] == (8, 8) and grid["distinct"] == 1
    varied = _room_sizes([room(8, 8), room(8, 8), room(12, 30), room(4, 5), room(5, 4), room(3, 20)])
    assert varied["share"] <= SAME_ROOM_MAX_PCT and varied["distinct"] == 4
    assert _room_sizes([room(8, 8)] * 3)["share"] == 0            # too few rooms to judge
    assert _room_sizes([room(8, 8)] * 4 + [room(2, 3)])["rooms"] == 4   # closets under 16 cells don't count


def test_review_round_one_cases(kit, tmp_path):
    cfg, Builder, paint, f = kit
    import fronts
    # chairs in tandem: block-shaped wooden chairs and unfolded folding chairs count
    for chair in ("woodChair1", "chairFoldingMetalUnfoldedBlack"):
        b = _room(Builder, paint)
        r = fronts.rot_facing(chair, "north")
        b.put(5, 1, 5, chair, r)
        b.put(5, 1, 6, chair, r)
        assert "chair-behind-chair" in _findings(cfg, b, tmp_path, chair), chair
    # a piano with wall behind one half only is refused
    b = _room(Builder, paint)
    b.put(4, 1, 13, "concreteShapes:cube")             # backing for one cell of a piano standing at z = 12
    with pytest.raises(ValueError):
        for x in range(2, 13):
            for side in ("north",):
                cells = f.covered_cells(b, x, 1, 12, "piano", fronts.rot_back_to("piano", side))
                if any(c[0] == 4 for c in cells) and len(cells) > 1:
                    f.back_to(b, x, 1, 12, "piano", side)
                    raise AssertionError("accepted")
    # stepped audience rows are rows
    b = _room(Builder, paint, sx=20, sz=20, sy=12)
    r = fronts.rot_facing("theaterSeatDownFullRed", "south")
    for row, (z, y) in enumerate(((6, 1), (8, 2), (10, 3))):
        if y > 1:
            b.fill(3, 1, z, 9, y - 1, z + 1, "concreteShapes:cube")
        for x in range(4, 9):
            b.put(x, y, z, "theaterSeatDownFullRed", r)
    assert "theater-seat-outside-rows" not in _findings(cfg, b, tmp_path, "stepped")


def test_review_round_two_cases(kit, tmp_path):
    cfg, Builder, paint, f = kit
    import fronts
    b = _room(Builder, paint)
    r = fronts.rot_facing("chairCampingRandomHelper", "north")
    b.put(5, 1, 5, "chairCampingRandomHelper", r)
    b.put(5, 1, 6, "chairCampingRandomHelper", r)
    assert "chair-behind-chair" in _findings(cfg, b, tmp_path, "camping")
    b = _room(Builder, paint)
    with pytest.raises(ValueError):                    # a frameless bed in the open needs a wall behind it
        f.face(b, 8, 1, 8, "bedNoFrameRandomHelperWhite", "north")
    b = _room(Builder, paint)                          # a floor ramp beside a window is no roof
    b.put(1, 1, 8, "concreteShapes:ramp", 1)
    b.put(0, 1, 8, "woodShapes:window01", 1)
    assert "roof-through-window" not in _findings(cfg, b, tmp_path, "ramp")


def test_review_round_three_cases(kit, tmp_path):
    cfg, Builder, paint, f = kit
    b = _room(Builder, paint)
    for x in range(2, 10):                             # a run of cabinets is no wall behind a bed
        b.put(x, 1, 5, "cntCabinetBottomBrokenDoor", 0)
    for x in (4, 5, 6, 7):
        with pytest.raises(ValueError, match="headboard"):
            f.back_to(b, x, 1, 6, "bed02RandomHelper", "south")
    b = _room(Builder, paint)
    b.put(8, 1, 8, "cntArmoireDoorsBrown", 0)
    assert f.by_door(b, 9, 1, 8) or f.by_door(b, 8, 1, 7) or f.by_door(b, 7, 1, 8) or f.by_door(b, 8, 1, 9)


def test_review_round_four_cases(kit):
    cfg, Builder, paint, f = kit
    b = _room(Builder, paint)
    b.clear(7, 1, 0, 9, 3, 0)
    b.put(8, 1, 0, "rollUpGate3x3White", 0)
    assert f.by_door(b, 8, 1, 1)                       # a tagged gate keeps its threshold
    b = _room(Builder, paint)
    b.put(8, 1, 0, "concreteShapes:doorTrim1mDouble", 0)
    assert not f.by_door(b, 8, 1, 2)                   # trim two cells away is no door


def test_review_round_five_cases(kit):
    cfg, Builder, paint, f = kit
    b = _room(Builder, paint)
    b.clear(8, 1, 0, 8, 2, 0)
    b.put(8, 1, 0, "commercialDoorV2Grey", 0)
    assert f.by_door(b, 8, 1, 2)                       # two cells straight through a door
    b.fill(7, 1, 1, 9, 3, 1, "concreteShapes:cube")
    assert not f.by_door(b, 8, 1, 2)                   # not past a wall that stands in between


def test_review_round_seven_catwalk_threshold(kit):
    cfg, Builder, paint, f = kit
    b = _room(Builder, paint)
    b.clear(8, 1, 0, 8, 2, 0)
    b.put(8, 1, 0, "commercialDoorV2Grey", 0)
    b.put(8, 1, 1, f.WALK, 0)
    assert f.by_door(b, 8, 1, 2)                       # a catwalk is walked through, not a wall
    b.put(8, 1, 1, "air")
    b.put(8, 1, 1, f.RAIL_ONLY, 1)
    assert f.by_door(b, 8, 1, 2)                       # nor is a rail standing on one edge of the cell


def test_sleeper_wakes_follow_the_tier_mix(kit):
    from prefab_builder import SLEEPER_WAKE_MIX, sleeper_wakes
    counts = [2, 0, 1, 3, 1, 2, 0, 1, 2, 1, 3, 2, 1, 1, 2, 1, 2, 1, 1, 2, 0, 7]
    rooms = sum(1 for n in counts[:-1] if n)
    for tier in (4, 5):
        wakes = sleeper_wakes(tier, counts, random.Random(tier))
        assert wakes[-1] == "attack"                                  # the loot room
        assert [w is None for w in wakes] == [n == 0 for n in counts]  # quiet rooms stay quiet
        for kind, share in SLEEPER_WAKE_MIX[tier].items():
            assert abs(wakes[:-1].count(kind) - rooms * share / 100) < 1, (tier, kind, wakes)
    # A room the script can't build as an ambush takes "attack" instead of "trigger".
    wakes = sleeper_wakes(5, counts, random.Random(5), triggerable={2, 3})
    assert set(i for i, w in enumerate(wakes) if w == "trigger") <= {2, 3}
    mix = SLEEPER_WAKE_MIX[5]
    assert abs(wakes.count("active") - rooms * mix["active"] / 100) < 1            # the shortfall goes to attack,
    assert abs(wakes.count("trigger") + wakes.count("attack")                      # not to active
               - rooms * (mix["trigger"] + mix["attack"]) / 100) < 1


def test_ambush_wires_its_own_channel_and_mostly_active_is_flagged(kit, tmp_path):
    cfg, Builder, paint, f = kit
    from sdtdkit.poi.design import _pacing
    from sdtdkit.poi.analyze import xml_props
    b = _room(Builder, paint)
    b.put(3, 1, 3, "keyRackBoxMetal01", 2)
    b.trigger(3, 1, 3, fires=(1,), unlock=True)                     # a gated door already uses channel 1
    first = b.ambush(1, 1, 1, 6, 4, 6, "GroupGenericZombie", 1, 2, entry=(2, 1, 2, 5, 3, 5))
    second = b.ambush(8, 1, 1, 14, 4, 6, "GroupGenericZombie", 1, 2)
    assert (first, second) == (2, 3)
    for z in (8, 11):
        b.sleeper_volume(1, 1, z, 14, 4, z + 2, "GroupGenericZombie", 1, 1)
    base = tmp_path / "ambush"
    b.save(str(base))
    props = xml_props(base)
    assert props["SleeperVolumeTriggeredBy"].split("#")[:2] == ["2", "3"]
    assert props["TriggerVolumeTriggers"] == "2#3"
    assert props["TriggerVolumeStart"].split("#")[0].replace(" ", "") == "2,1,2"
    stats, findings = _pacing(5, props, [], None, None)
    assert stats["wake_types"] == {"active": 2, "trigger": 2}
    assert "sleepers-mostly-active" not in {x["check"] for x in findings}
    for z in range(1, 15, 2):
        b.sleeper_volume(1, 1, z, 14, 4, z, "GroupGenericZombie", 1, 1)
    b.save(str(base))
    stats, findings = _pacing(5, xml_props(base), [], None, None)
    assert "sleepers-mostly-active" in {x["check"] for x in findings}
    assert "sleepers-mostly-active" not in {x["check"] for x in _pacing(3, xml_props(base), [], None, None)[1]}


def test_wake_count_reads_scripts_default_flags_and_guards_channels(kit, tmp_path):
    cfg, Builder, paint, f = kit
    import pytest as _pytest
    from prefab_builder import sleeper_wakes
    from sdtdkit.poi.design import _pacing
    # Volumes spawning from an SVS script count even with a group maximum of 0; missing flags read as active.
    props = {"SleeperVolumeGroup": ",".join(["GroupGenericZombie,1,1"] * 4 + ["GroupAllFeral,0,0"] * 4),
             "SleeperVolumeFlags": "0,0,0,0,3,3,3,3", **{f"SVS{i}": "spawn GroupAllFeral 1^waitalive 0" for i in range(4, 8)}}
    stats, findings = _pacing(5, props, [], None, None)
    assert stats["wake_types"] == {"active": 4, "trigger": 4}
    assert "sleepers-mostly-active" not in {x["check"] for x in findings}
    stats, findings = _pacing(5, {"SleeperVolumeGroup": props["SleeperVolumeGroup"].replace("0,0", "1,1")}, [], None, None)
    assert stats["wake_types"] == {"active": 8}
    assert "sleepers-mostly-active" in {x["check"] for x in findings}
    # An iterator works like the set it lists.
    counts = [1, 1, 1, 1, 1, 7]
    assert sleeper_wakes(5, counts, random.Random(0), triggerable=iter([0, 1])) == \
        sleeper_wakes(5, counts, random.Random(0), triggerable={0, 1})
    # A gate wired after an ambush can't share its channel.
    b = _room(Builder, paint)
    ch = b.ambush(1, 1, 1, 6, 4, 6, "GroupGenericZombie", 1, 2)
    b.put(3, 1, 9, "keyRackBoxMetal01", 2)
    with _pytest.raises(ValueError):
        b.trigger(3, 1, 9, fires=(ch,), unlock=True)
    b.trigger(3, 1, 9, fires=(b.free_channel(),), unlock=True)


def test_wake_check_reads_script_only_pois_and_trigger_takes_iterators(kit, tmp_path):
    cfg, Builder, paint, f = kit
    from sdtdkit.poi.design import _pacing
    # Every volume spawns from its script: the early return for no group maxima still reports the wakes.
    props = {"SleeperVolumeGroup": ",".join(["GroupAllFeral,0,0"] * 4), "SleeperVolumeFlags": "0,0,0,0",
             **{f"SVS{i}": "spawn GroupAllFeral 2^waitalive 0" for i in range(4)}}
    stats, findings = _pacing(5, props, [], None, None)
    assert stats["wake_types"] == {"active": 4}
    assert "sleepers-mostly-active" in {x["check"] for x in findings}
    # A script that only plays a sound named *_spawn spawns nobody.
    props["SVS3"] = "sound horde_spawn"
    assert _pacing(5, props, [], None, None)[0]["wake_types"] == {"active": 3}
    b = _room(Builder, paint)
    b.put(3, 1, 9, "keyRackBoxMetal01", 2)
    b.trigger(3, 1, 9, fires=iter([1]), unlock=True)
    assert b.triggers[(3, 1, 9)][0] == (1,)


def _yard(Builder, paint, sx=16, sz=16, sy=10):
    """Open ground: a slab at y 0 and nothing round it."""
    b = Builder(sx, sy, sz)
    b.props = [("PrefabSize", f"{sx}, {sy}, {sz}"), ("YOffset", "0"), ("DifficultyTier", "1")]
    b.fill(0, 0, 0, sx - 1, 0, sz - 1, "concreteShapes:cube", 0, paint(2))
    return b


def test_off_centre_post_caps_are_flagged(kit, tmp_path):
    """The first fort's wall posts: two cubes, a pillar50 and a pole in one corner on top; its gate piers: a
    cubeQuarter on each cell of a pier three long."""
    cfg, Builder, paint, f = kit
    b = _yard(Builder, paint)
    for x in (3, 7):                                        # posts with a pole sticking up off their centre
        b.fill(x, 1, 3, x, 2, 3, "woodShapes:cube")
        b.put(x, 3, 3, "woodShapes:pillar50")
        b.put(x, 4, 3, "woodShapes:pole")
    for z in (8, 9, 10):                                   # a gate pier with a half-depth bar on each cell
        b.fill(12, 1, z, 12, 4, z, "woodShapes:cube")
        b.put(12, 5, z, "woodShapes:cubeQuarter")
    found = _findings(cfg, b, tmp_path, "caps")["post-cap-off-centre"]
    assert sorted(found["cells"]) == [(3, 3, 3), (7, 3, 3), (12, 5, 8), (12, 5, 9), (12, 5, 10)]

    good = _yard(Builder, paint)
    good.fill(3, 1, 3, 3, 2, 3, "woodShapes:cube")
    good.put(3, 3, 3, "woodShapes:pillar100")              # flush and full-width: what the user accepted
    good.fill(7, 1, 3, 7, 2, 3, "woodShapes:cube")
    good.put(7, 3, 3, "woodShapes:pillar50")               # a centred finial
    good.fill(10, 1, 3, 10, 2, 3, "woodShapes:cube")
    for y in (3, 4, 5):
        good.put(10, y, 3, "woodShapes:pole")               # a mast, not a stray piece
    good.fill(2, 1, 12, 9, 2, 12, "woodShapes:cube")       # a wall with coping along its top
    for x in range(2, 10):
        good.put(x, 3, 12, "woodShapes:cubeQuarter")
    good.fill(13, 1, 3, 13, 2, 3, "woodShapes:cube")
    good.put(13, 3, 3, "woodShapes:pole")
    good.put(13, 4, 3, "woodShapes:plate")                  # a pole under a roof plate holds the roof up
    assert "post-cap-off-centre" not in _findings(cfg, good, tmp_path, "capped")


def test_log_and_board_paints_on_posts_and_stairs(kit, tmp_path):
    cfg, Builder, paint, f = kit
    b = _yard(Builder, paint)
    for x in (3, 6, 9):                                    # free-standing timber posts painted Log_cabin
        b.fill(x, 1, 3, x, 3, 3, "woodShapes:cube", 0, paint(16))
    f.stair_flight(b, 12, 1, 6, "north", steps=3, width=1, name="woodShapes:stairsFilledVerticalUV",
                   fill="woodShapes:cube", tex=paint(125))
    found = _findings(cfg, b, tmp_path, "banded")
    assert "16 Log_cabin" in found["banded-paint-on-column"]["message"] and len(found["banded-paint-on-column"]["cells"]) == 3
    assert len(found["banded-paint-on-stairs"]["cells"]) == 3

    good = _yard(Builder, paint)
    good.fill(2, 1, 8, 12, 3, 8, "woodShapes:cube", 0, paint(16))    # a log wall: its door jambs show log ends
    good.clear(6, 1, 8, 6, 2, 8)
    good.put(6, 1, 8, "interiorDoorOldBrown", 0)
    for x in (3, 6, 9):
        good.fill(x, 1, 3, x, 3, 3, "woodShapes:cube", 0, paint(12))
    f.stair_flight(good, 12, 1, 2, "north", steps=3, width=1, name="woodShapes:stairsFilledVerticalUV",
                   fill="woodShapes:cube", tex=paint(11))
    found = _findings(cfg, good, tmp_path, "plain")
    assert "banded-paint-on-column" not in found and "banded-paint-on-stairs" not in found


def _flat_roof(Builder, paint):
    """A slab at y 3 on posts, surfaced with concrete plates laid flat at y 4 (x 2..11, z 2..11)."""
    b = _yard(Builder, paint, sy=10)
    for x in (2, 11):
        for z in (2, 11):
            b.fill(x, 1, z, x, 2, z, "concreteShapes:cube")
    b.fill(2, 3, 2, 11, 3, 11, "concreteShapes:cube")
    import details as d
    for x in range(2, 12):
        for z in range(2, 12):
            d.put_toward(b, x, 4, z, "concreteShapes:plate", "bottom")
    return b


def test_stamp_over_kept_plates_warns_and_design_flags_it(kit, tmp_path):
    """The first fort's rooftop AC unit: stamped onto a roof's plates, it kept them in place of its base layer and
    its cornerRound pieces hovered over them."""
    cfg, Builder, paint, f = kit
    b = _flat_roof(Builder, paint)
    with pytest.warns(UserWarning, match="hover"):
        res = b.stamp("part_greeble_rooftop_03", 4, 4, 4)
    assert res["placed"] == 4 and res["floating"] == [(5, 5, 5), (5, 5, 6), (6, 5, 5), (6, 5, 6)]
    assert "replace=True" in res["warning"]
    found = _findings(cfg, b, tmp_path, "hovering")["floating-on-slab"]
    assert sorted(found["cells"]) == res["floating"] and found["blocks"] == ["cornerRound"]

    b = _flat_roof(Builder, paint)
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        res = b.stamp("part_greeble_rooftop_03", 4, 4, 4, replace=True)
    assert res["floating"] == [] and "warning" not in res
    assert "floating-on-slab" not in _findings(cfg, b, tmp_path, "seated")      # the rest of the plates carry nothing

    b = _flat_roof(Builder, paint)
    b.fill(3, 5, 3, 4, 5, 3, "concreteShapes:cube")        # kept cubes carry the part's blocks: no warning
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        assert b.stamp("part_porch_01", 3, 5, 3)["floating"] == []


def test_props_on_plate_floor_are_flagged(kit, tmp_path):
    cfg, Builder, paint, f = kit
    b = _flat_roof(Builder, paint)
    for x in (4, 6, 8):
        b.put(x, 5, 6, "cntAmmoPileSmall", 0)              # three piles a block over the plates
    found = _findings(cfg, b, tmp_path, "piles")["floating-on-slab"]
    assert found["severity"] == "warn"
    assert sorted(found["cells"]) == [(4, 5, 6), (6, 5, 6), (8, 5, 6)]
    b = _flat_roof(Builder, paint)
    b.put(4, 5, 6, "cntAmmoPileSmall", 0)                  # vanilla leaves the odd one like this
    b.put(6, 5, 6, "cntAmmoPileSmall", 0)
    assert _findings(cfg, b, tmp_path, "two")["floating-on-slab"]["severity"] == "info"


def test_door_sill_meeting_yard_terrain_is_blended(kit, tmp_path):
    """A floor slab under a doorway is marked inside, but the yard's terrain meets it: left at air density the dirt
    dips away from the sill (seen in game at two forts' doors). Save gives it the terrain-edge density."""
    cfg, Builder, paint, _ = kit
    from sdtdkit.poi.design import measure
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/sdtdkit/poi/scripts"))
    import terrain
    b = Builder(12, 8, 12)
    b.props = [("PrefabSize", "12, 8, 12"), ("YOffset", "-3"), ("DifficultyTier", "1")]
    b.fill(0, 0, 0, 11, 1, 11, "terrainFiller")
    b.fill(0, 2, 0, 11, 2, 11, "terrGravel")
    # a hut: slab at grade, walls on it, a doorway in the south wall; the slab under the doorway is inside
    b.fill(3, 2, 5, 8, 2, 10, "concreteShapes:cube", 0, paint(2))
    b.fill(3, 3, 5, 8, 6, 10, "concreteShapes:cube", 0, paint(2))
    b.clear(4, 3, 6, 7, 5, 9)
    b.mark_inside(4, 3, 6, 7, 5, 9)
    b.clear(5, 3, 5, 5, 4, 5)
    b.mark_inside(5, 2, 5, 5, 4, 5)
    base = str(tmp_path / "hut")
    b.save(base)
    from tts import Prefab
    p = Prefab(base + ".tts")
    assert p.density[5, 2, 5] == terrain.EDGE_DENSITY            # the sill under the doorway
    assert p.density[5, 2, 3] == terrain.EDGE_DENSITY            # the slab under the wall beside it, as before
    assert not [f for f in measure(cfg, Path(base))["findings"] if f["check"] == "terrain-gap"]


def test_sign_letters_off_their_board_are_flagged(kit, tmp_path):
    """A pole sign's board was a sheet at the far side of its cell, and the letters floated nearly a block off it in
    game. On a cube, or a sheet on the letters' side of its cell, they touch."""
    cfg, Builder, paint, _ = kit
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/sdtdkit/poi/scripts"))
    import details

    def sign(toward):
        b = Builder(10, 6, 6)
        b.props = [("PrefabSize", "10, 6, 6"), ("YOffset", "0"), ("DifficultyTier", "1")]
        b.fill(0, 0, 0, 9, 0, 5, "concreteShapes:cube", 0, paint(2))
        for x in range(2, 8):
            details.put_toward(b, x, 3, 3, "corrugatedMetalShapes:plate", toward, tex=paint(153))
        for i, c in enumerate("truck"):
            details.put_facing(b, 2 + i, 3, 2, "corrugatedMetalShapes:signLetter_" + c, "south", tex=paint(151))
        return b
    assert "sign-letters-off-board" in _findings(cfg, sign("north"), tmp_path, "far")
    assert "sign-letters-off-board" not in _findings(cfg, sign("south"), tmp_path, "near")


def test_a_lantern_hung_below_the_ceiling_is_flagged(kit, tmp_path):
    """A lookout's lantern was put a cell below its ceiling and its hook ended in mid-air in game. Right under a
    cube, or under a plate laid at the bottom of its cell, it hangs from something."""
    cfg, Builder, paint, _ = kit
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/sdtdkit/poi/scripts"))
    import details

    def lookout(lantern_y, plate=None):
        b = _room(Builder, paint, 8, 8, 8)
        if plate:
            details.put_toward(b, 4, 5, 4, "woodShapes:plate", plate, tex=paint(2))
        else:
            b.put(4, 5, 4, "woodShapes:cube", 0, paint(2))
        b.put(4, lantern_y, 4, "lanternOld_04", 0)
        return b
    assert "hung-off-ceiling" in _findings(cfg, lookout(3), tmp_path, "low")
    assert "hung-off-ceiling" in _findings(cfg, lookout(4, plate="top"), tmp_path, "plate_top")
    assert "hung-off-ceiling" not in _findings(cfg, lookout(4), tmp_path, "under")
    assert "hung-off-ceiling" not in _findings(cfg, lookout(4, plate="bottom"), tmp_path, "plate_bottom")


def test_rungs_over_a_flight_are_flagged(kit, tmp_path):
    """Grab-iron rungs (ladderRails) put on a wall beside a flight stood across the stairway in game; they don't stop
    movement, so the walk checks passed. Beside the flight they're fine."""
    cfg, Builder, paint, f = kit

    def flight(rung_x):
        b = _room(Builder, paint, 12, 12, 10)
        f.stair_flight(b, 5, 1, 2, "north", steps=4, width=1)
        b.put(rung_x, 4, 4, "corrugatedMetalShapes:ladderRails", 1, paint(2))
        return b
    assert "ladder-over-stairs" in _findings(cfg, flight(5), tmp_path, "over")
    assert "ladder-over-stairs" not in _findings(cfg, flight(8), tmp_path, "beside")


def test_sleeper_targets_and_plan(kit):
    from prefab_builder import ROOM_PEAK, SLEEPER_TARGETS, sleeper_plan, sleeper_total
    for tier, (total, peak) in SLEEPER_TARGETS.items():
        caps = [peak] * 60 + [0, 0, 20]
        counts = sleeper_plan(tier, caps, random.Random(tier))
        assert sum(counts) == total and counts[-1] == peak and max(counts[:-1]) <= ROOM_PEAK[tier]
    small = sleeper_plan(4, [4] * 30 + [6], random.Random(1))                    # a loot room with six spots takes six
    assert small[-1] == 6 and sum(small) == SLEEPER_TARGETS[4][0]
    with pytest.raises(ValueError, match="at least 5"):
        sleeper_plan(4, [4] * 30 + [4], random.Random(1))
    # total= is met exactly, with a loot room to match; without it, rooms that can't hold the usual total get what they can
    assert sleeper_plan(4, [2, 2, 12], random.Random(1), total=5) == [0, 0, 5]
    tight = sleeper_plan(4, [2] * 20 + [7], random.Random(1))
    assert tight[-1] == 7 and sum(tight) == 7 + 2 * 15 < SLEEPER_TARGETS[4][0]
    with pytest.raises(ValueError, match="more spawn sites"):
        sleeper_plan(4, [2] * 10 + [7], random.Random(1))
    # vanilla's total hardly grows with the floor, up to buildings bigger than its biggest
    assert [sleeper_total(3, f) for f in (None, 300, 1229, 1850, 2458, 9000)] == [23, 23, 23, 25, 27, 27]
    assert [sleeper_total(5, f) for f in (1000, 1710, 3443, 7385, 20000)] == [136, 136, 176, 176, 226]


def test_loot_fight_counts_linked_rooms_and_waves(kit, tmp_path):
    cfg, Builder, paint, f = kit
    from sdtdkit.poi.analyze import xml_props
    from sdtdkit.poi.design import _loot_fight, _pacing, _spawn_maxima
    b = _room(Builder, paint)
    b.sleeper_volume(1, 1, 1, 6, 4, 6, "GroupGenericZombie", 3, 3, link=2, boss=True)                # the loot room
    b.sleeper_volume(1, 1, 5, 6, 4, 6, "GroupGenericZombie", 1, 1)                                   # in it too
    b.sleeper_volume(9, 1, 9, 12, 4, 12, "GroupGenericZombie", 2, 2, link=2)                         # its closet
    b.sleeper_volume(9, 1, 1, 12, 4, 4, "GroupGenericZombie", 1, 2)
    b.sleeper_volume(1, 1, 9, 4, 4, 12, "GroupGenericZombie", 1, 1, link=1)
    base = tmp_path / "linked"
    b.save(str(base))
    props = xml_props(base)
    assert props["SleeperVolumeGroupId"] == "2,0,2,0,1"
    loot = dict(open=False, at=(3, 1, 3), _cells={(x, 1, z) for x in range(1, 7) for z in range(1, 7)})
    assert _loot_fight(props, loot, 0, _spawn_maxima(props)) == {0, 1, 2}
    stats, findings = _pacing(3, props, [], loot, dict(volume=0))
    assert stats["loot_spawn_max"] == 6 and "light-loot-encounter" not in {x["check"] for x in findings}
    assert "few-sleepers" in {x["check"] for x in findings}                      # nine in a tier 3
    props["SVS0"] = "sound x^spawn GroupAllFeral 1 2^waitalive 0^spawn GroupAllFeral 3^spawn GroupAllFeral"
    props["SVS3"] = "label a^spawn GroupPrison 1^waitalive 0^loop a 3^/spawn GroupPrison 9^spawn GroupPrison 2"
    assert _spawn_maxima(props) == [3 + 2 + 3 + 1, 1, 2, 2 + 3 + 2, 1]
    legacy = {"SleeperVolumeStart": "1,1,1#2,2,2", "SleeperVolumeGroup": "GroupPrison,GroupPrison", "SVS1": "spawn GroupPrison 3"}
    assert _spawn_maxima(legacy) == [5, 8]
    fired = dict(props, SleeperVolumeFlags="2,0,3,0,0")                          # the closet waits for its channel
    assert _loot_fight(fired, loot, 0, _spawn_maxima(fired)) == {0, 1}
    assert _pacing(4, props, [], loot, None)[0]["loot_spawn_max"] is None


def test_rebalance_sleepers(kit, tmp_path):
    """Raises the loot room to the tier's fight, within its spots or with new ones on free floor, and leaves the rest."""
    import numpy as np
    cfg, Builder, paint, f = kit
    from sdtdkit.poi import edit
    from sdtdkit.poi.analyze import xml_props
    from sdtdkit.poi.scripts.tts import Prefab, read_nim

    def build(name, tier, spots, **kw):
        b = _room(Builder, paint)
        b.props = [("PrefabSize", "16, 10, 16"), ("YOffset", "0"), ("DifficultyTier", str(tier))]
        b.fill(8, 1, 1, 8, 4, 14, "concreteShapes:cube", 0, paint(2))            # two rooms
        b.put(12, 1, 13, next(n for n in sorted(b.game.blocks) if n.startswith("cntLootChestHero")), 2)
        for x, z in spots:
            b.put(x, 1, z, "sleeperSit", 0)
        b.put(3, 1, 3, "sleeperBack", 0)
        b.sleeper_volume(9, 1, 1, 14, 4, 14, kw.get("group", "GroupGenericZombie"), 1, 2, boss=True, trigger="attack")
        b.sleeper_volume(1, 1, 1, 7, 4, 14, "GroupGenericZombie", 1, 1)
        b.save(str(tmp_path / name))
        return tmp_path / name

    base = build("bal", 4, [(10, 3), (12, 5)])
    old = {f.name: f.read_bytes() for f in tmp_path.iterdir()}
    res = edit(cfg, "rebalance-sleepers", str(base), str(tmp_path / "out/bal"))
    assert res["ok"], res["output"]
    assert {f.name: f.read_bytes() for f in tmp_path.iterdir() if f.is_file()} == old
    before, after = xml_props(base), xml_props(tmp_path / "out/bal")
    groups = after.pop("SleeperVolumeGroup").split(",")
    assert groups[:3] == ["GroupZomBadass", "7", "8"] and int(groups[5]) <= 6     # the spread between runs stays one
    before.pop("SleeperVolumeGroup")
    assert before == after
    a, b_ = Prefab(f"{base}.tts"), Prefab(str(tmp_path / "out/bal.tts"))
    names = read_nim(str(tmp_path / "out/bal.blocks.nim"))[1]
    changed = [(int(x), int(y), int(z)) for z, y, x in np.argwhere(a.blocks != b_.blocks)]
    new = [names[int(b_.blocks[z, y, x]) & 0xFFFF] for x, y, z in changed]
    assert all(int(a.blocks[z, y, x]) == 0 for x, y, z in changed) and all("leeper" in n for n in new)
    loot = [n for (x, _, _), n in zip(changed, new) if x > 8]
    assert len(loot) + 2 == 11 and sum(not n.startswith("infested") for n in loot) + 2 == 8       # and one each, also infested
    assert all(y == 1 for _, y, _ in changed)
    # a themed room keeps its group, and running it again changes nothing
    themed = build("themed", 4, [(10, 3), (12, 5)], group="GroupZomSoldier")
    assert edit(cfg, "rebalance-sleepers", str(themed), str(tmp_path / "out/themed"))["ok"]
    assert xml_props(tmp_path / "out/themed")["SleeperVolumeGroup"].startswith("GroupZomSoldier,7,8")
    assert edit(cfg, "rebalance-sleepers", str(tmp_path / "out/themed"), str(tmp_path / "twice/themed"))["ok"]
    assert (tmp_path / "out/themed.tts").read_bytes() == (tmp_path / "twice/themed.tts").read_bytes()
    assert xml_props(tmp_path / "out/themed") == xml_props(tmp_path / "twice/themed")
    res = edit(cfg, "rebalance-sleepers", str(build("trader", 0, [])), str(tmp_path / "out/trader"))
    assert not res["ok"] and "tier 0" in " ".join(res["output"])


def test_rebalance_counts_what_the_game_does(kit, tmp_path):
    """Spots another volume keeps, waves and links count as in game, and new spots go where a player can walk, dry."""
    import numpy as np
    cfg, Builder, paint, f = kit
    from sdtdkit.poi import edit
    from sdtdkit.poi.analyze import xml_props
    from sdtdkit.poi.scripts.tts import Prefab

    def build(name, tier, loot=(1, 2), spots=((10, 3), (12, 5)), change=lambda b: None):
        b = _room(Builder, paint)
        b.props = [("PrefabSize", "16, 10, 16"), ("YOffset", "0"), ("DifficultyTier", str(tier))]
        b.fill(8, 1, 1, 8, 4, 14, "concreteShapes:cube", 0, paint(2))
        b.put(12, 1, 13, next(n for n in sorted(b.game.blocks) if n.startswith("cntLootChestHero")), 2)
        for x, z in (*spots, (3, 3)):
            b.put(x, 1, z, "sleeperSit", 0)
        b.sleeper_volume(9, 1, 1, 14, 4, 14, "GroupZomSoldier", *loot, boss=True, trigger="attack", link=1)
        b.sleeper_volume(1, 1, 1, 7, 4, 14, "GroupGenericZombie", 1, 1, priority=False)
        change(b)
        b.save(str(tmp_path / name))
        return tmp_path / name

    def run(base, edit_xml=lambda t: t):
        x = base.with_name(base.name + ".xml")
        x.write_text(edit_xml(x.read_text()))
        res = edit(cfg, "rebalance-sleepers", str(base), str(tmp_path / "out" / base.name))
        assert res["ok"], res["output"]
        groups = xml_props(tmp_path / "out" / base.name)["SleeperVolumeGroup"].split(",")
        a, b = Prefab(f"{base}.tts"), Prefab(str(tmp_path / "out" / f"{base.name}.tts"))
        return [int(n) for n in groups[2::3]], {(int(x), int(y), int(z)) for z, y, x in np.argwhere(a.blocks != b.blocks)}, a, b

    # a script's waves and a linked closet are part of the fight already: six is six
    def closet(b):
        b.sleeper_volume(1, 1, 10, 7, 4, 14, "GroupGenericZombie", 2, 2, link=1)
    many = tuple((x, z) for x in (10, 12, 14) for z in (2, 4, 6))
    counts, new, _, _ = run(build("waves", 3, (2, 2), many, closet),
                            lambda t: t.replace("</prefab>", '  <property name="SVS0" value="spawn GroupAllFeral 1^spawn GroupAllFeral 1" />\n</prefab>'))
    assert counts[0] == 2 and counts[2] == 2 and all(x < 8 for x, _, _ in new)

    # waves need spots as well: four spots hold two and a wave of two, not four and the wave
    counts, new, _, _ = run(build("wave", 3, (2, 2), ((10, 3), (12, 5), (14, 3), (10, 7))),
                            lambda t: t.replace("</prefab>", '  <property name="SVS0" value="spawn GroupAllFeral 2" />\n</prefab>'))
    assert counts[0] == 4 and 4 + sum(x > 8 for x, _, _ in new) >= 8             # six zombies, 8.1 on an infested quest

    # two linked rooms are one fight, which stays smaller than the loot room's
    def hall(b):
        for z in (1, 8):
            b.sleeper_volume(1, 1, z, 7, 4, z + 6, "GroupGenericZombie", 1, 2, priority=False, link=2)
        for x in (2, 4, 6):
            for z in (1, 3, 5, 9, 11, 13):
                b.put(x, 1, z, "sleeperSit", 0)
        del b.volumes[1]
    counts, _, _, _ = run(build("hall", 4, (1, 2), many, hall))
    assert counts[0] == 8 and 4 < counts[1] + counts[2] <= 6

    # a volume whose spots spawn a kind of their own gets no ordinary ones
    def vultures(b):
        special = next(n for n in sorted(b.game.blocks) if b.game.props(n).get("Class") == "Sleeper" and b.game.props(n).get("SpawnGroup"))
        for x, z in ((10, 3), (12, 5)):
            b.put(x, 1, z, "air")
            b.put(x, 1, z, special, 0)
    counts, new, _, _ = run(build("vultures", 4, (1, 2), change=vultures))
    assert counts[0] == 2 and all(x < 8 for x, _, _ in new)

    # the spots in a priority volume's box are that volume's
    def nook(b):
        b.sleeper_volume(9, 1, 1, 14, 4, 6, "GroupGenericZombie", 1, 1, trigger="attack")
    counts, new, _, _ = run(build("nook", 2, (1, 1), ((10, 3), (12, 5), (10, 10)), nook))
    assert counts[0] == 3 and counts[2] == 1                                     # the nook's one is in the fight of four
    assert sum(x > 8 and z > 6 for x, _, z in new) == 5                          # six on an infested quest, one was there

    # a flooded half, and one behind a gap too low to walk through
    def flood(b):
        b.fill(9, 1, 8, 14, 1, 8, "concreteShapes:cube", 0, paint(2))
        b.fill(9, 2, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
        b.put(11, 1, 8, "air")
    base = build("low", 5, (1, 2), change=flood)
    counts, new, _, _ = run(base)
    assert new and all(z < 8 for x, _, z in new if x > 8)
    wet = build("wet", 5, (1, 2))
    p = Prefab(f"{wet}.tts")
    p.water[1:3, 6:14, 9:14] = 0                                                 # (z, y, x) below
    for z in range(6, 13):
        p.water[z, 1, 9:14] = 19500
    p.save(f"{wet}.tts")
    counts, new, a, b = run(wet)
    assert new and all(z < 6 or z > 12 or x > 13 for x, _, z in new if x > 8) and (a.water == b.water).all()

    old = build("old", 4)
    x = old.with_name("old.xml")
    x.write_text(re.sub(r'(SleeperVolumeGroup" value=")[^"]*', r"\1GroupLabWorker", x.read_text()))
    res = edit(cfg, "rebalance-sleepers", str(old), str(tmp_path / "out/old"))
    assert not res["ok"] and "nothing was changed" in " ".join(res["output"])


def test_rebalance_near_halves_and_diagonals(kit, tmp_path):
    """A floor made of another block's half is a floor, and nothing goes near a multi-block turned 45 degrees."""
    import numpy as np
    cfg, Builder, paint, f = kit
    from sdtdkit.poi import edit
    from sdtdkit.poi.scripts.tts import Prefab
    b = _room(Builder, paint)
    b.props = [("PrefabSize", "16, 10, 16"), ("YOffset", "0"), ("DifficultyTier", "4")]
    b.put(12, 1, 13, next(n for n in sorted(b.game.blocks) if n.startswith("cntLootChestHero")), 2)
    b.put(4, 1, 4, "sleeperSit", 0)
    b.sleeper_volume(1, 1, 1, 14, 4, 14, "GroupZomSoldier", 1, 1, boss=True, trigger="attack")
    b.save(str(tmp_path / "turned"))
    p = Prefab(str(tmp_path / "turned.tts"))
    from sdtdkit.poi.scripts.tts import read_nim, write_nim
    version, names = read_nim(str(tmp_path / "turned.blocks.nim"))
    bid = max(names) + 1
    names[bid] = "cntGunSafe"                                                    # 1 x 2 x 1, at rotation 24
    write_nim(str(tmp_path / "turned.blocks.nim"), version, names)
    p.blocks[8, 1, 8] = bid | (24 << 16)
    p.save(str(tmp_path / "turned.tts"))
    res = edit(cfg, "rebalance-sleepers", str(tmp_path / "turned"), str(tmp_path / "out/turned"))
    assert res["ok"], res["output"]
    q = Prefab(str(tmp_path / "out/turned.tts"))
    new = [(int(x), int(y), int(z)) for z, y, x in np.argwhere(p.blocks != q.blocks)]
    assert new and all(max(abs(x - 8), abs(z - 8)) > 1 for x, _, z in new)


def test_old_prefabs_are_not_written_back(kit):
    """Version 17 packs blocks another way: writing it back would turn every block."""
    import struct
    from sdtdkit.poi.analyze import _game
    from sdtdkit.poi.scripts.tts import Prefab
    pois = _game(kit[0]) / "Data/Prefabs/POIs"
    old = next((f for f in sorted(pois.glob("*.tts")) if struct.unpack_from("<I", f.read_bytes(), 4)[0] == 17), None)
    if old is None:
        pytest.skip("this game version has no version 17 prefabs left")
    with pytest.raises(AssertionError, match="read-only"):
        Prefab(str(old)).tobytes()
