"""POI design checks and the furnishing helpers, on tiny prefabs built in a temp folder. Needs a configured game
install (block definitions); skipped without one."""

import random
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
    return {f["check"]: f for f in measure(cfg, base)["findings"]}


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
