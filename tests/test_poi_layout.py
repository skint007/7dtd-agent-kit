"""The in-game walk checks (poi/layout.py) and the helpers that avoid them, on tiny prefabs built in a temp folder.
Needs a configured game install (block definitions); skipped without one."""

import importlib
import sys
from pathlib import Path

import pytest

from sdtdkit import config
from sdtdkit.poi.analyze import lot_size_problem, lot_tag_problem


def _cfg():
    try:
        cfg = config.load()
        from sdtdkit.poi.analyze import _game, _gamedata
        _game(cfg)
        _gamedata(cfg)
        return cfg
    except Exception as e:        # no install on this machine
        pytest.skip(f"no game install configured: {e}")


@pytest.fixture(scope="module")
def kit():
    cfg = _cfg()
    from sdtdkit.poi import scripts
    sys.path.insert(0, str(Path(scripts.__file__).parent))
    import exterior
    import furnish
    from prefab_builder import Builder, paint
    return cfg, Builder, paint, furnish, exterior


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


def _grid(cfg, b, tmp_path, name):
    design = importlib.import_module("sdtdkit.poi.design")
    base = tmp_path / name
    b.save(str(base))
    return design._Grid(cfg, base)


def _checks(cfg, b, tmp_path, name):
    layout = importlib.import_module("sdtdkit.poi.layout")
    g = _grid(cfg, b, tmp_path, name)
    found = {}
    for _stats, findings in (layout.windows_and_doors(g), layout.fences(g), layout.doors_walked_round(g),
                             layout.doors_and_their_ways(g), layout.on_flat_plates(g), layout.bathrooms_without_floor(g),
                             layout.window_glazing(g)):
        found.update({f["check"]: f for f in findings})
    return found


def test_lot_sizes():
    assert lot_size_problem("commercial", 60, 60) is None
    assert lot_size_problem("commercial", 48, 58)[0] == "error"
    assert "60x60" in lot_size_problem("commercial", 48, 58)[1]
    assert lot_size_problem("rural", 40, 42) is None                 # rural lots take custom sizes
    assert lot_size_problem("wilderness", 37, 51) is None
    assert lot_size_problem("rural, countrytown", 40, 42)[0] == "warn"
    assert lot_tag_problem("countrytown")[0] == "error"
    assert lot_tag_problem("rural, countrytown")[0] == "warn"
    assert lot_tag_problem("countrytown, nodiagonal") is None and lot_tag_problem("commercial") is None


def test_props_and_hangings_by_windows_doors_and_clocks(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    b = _room(Builder, paint)
    for y in (1, 2):
        b.put(5, y, 0, "woodShapes:window01", 0)
    b.put(5, 1, 1, "cntFileCabinetTallRandomLootHelper", 2)           # stands in front of the window
    b.clear(10, 1, 0, 10, 2, 0)
    b.put(10, 1, 0, "commercialDoorV2Grey", 0)
    b.put(10, 3, 1, "pictureSmallRandomHelper", fronts_rot(f, "pictureSmallRandomHelper", "south"))   # over the door
    b.put(5, 2, 14, "wallClock", fronts_rot(f, "wallClock", "north"))                 # at eye height
    b.put(3, 3, 14, "signExitFrameMount", fronts_rot(f, "signExitFrameMount", "north"))   # on a blank wall
    found = _checks(cfg, b, tmp_path, "bad")
    for check in ("prop-in-front-of-window", "mounted-over-door", "clock-too-low", "exit-sign-off-doorway"):
        assert check in found, check

    b = _room(Builder, paint)
    for y in (1, 2):
        b.put(5, y, 0, "woodShapes:window01", 0)
    with pytest.raises(ValueError, match="window"):
        f.back_to(b, 5, 1, 1, "cntFileCabinetTallRandomLootHelper", "south")
    b.clear(10, 1, 0, 10, 2, 0)
    b.put(10, 1, 0, "commercialDoorV2Grey", 0)
    assert not f.hang(b, 10, 3, 1, "pictureSmallRandomHelper", "south")           # the exit sign's place
    assert f.exit_sign(b, (10, 1, 0), "north")
    assert b.name(10, 3, 1) == f.EXIT_SIGN
    assert not f.hang(b, 5, 2, 14, "wallClock", "north")                          # too low
    assert f.hang(b, 5, 3, 14, "wallClock", "north")
    found = _checks(cfg, b, tmp_path, "good")
    for check in ("prop-in-front-of-window", "mounted-over-door", "clock-too-low", "exit-sign-off-doorway"):
        assert check not in found, check


def fronts_rot(f, name, side):
    import fronts
    return fronts.rot_back_to(name, side)


def _ground(Builder, sx=30, sz=30):
    b = Builder(sx, 6, sz)
    b.props = [("PrefabSize", f"{sx}, 6, {sz}"), ("YOffset", "0")]
    b.fill(0, 0, 0, sx - 1, 0, sz - 1, "terrDirt")
    return b


def test_fences_join_at_corners_and_dont_double(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    b = _ground(Builder)
    for x in range(5, 15):                                 # two straight lines, the way the first library built them
        b.put(x, 1, 5, "chainlinkFenceBottomRail", 0)
    for z in range(5, 15):
        b.put(4, 1, z, "chainlinkFenceBottomRail", 1)
    for x in range(5, 15):                                 # and a second line a block inside the first
        b.put(x, 1, 6, "chainlinkFenceBottomRail", 0)
    for x in (20, 21, 24, 25):                             # a line with a two-cell hole in it
        b.put(x, 1, 20, "chainlinkFenceBottomRail", 0)
    found = _checks(cfg, b, tmp_path, "bad")
    for check in ("fence-corner", "fence-doubled", "fence-gap"):
        assert check in found, check

    b = _ground(Builder)
    out = ex.fence(b, [(2, 2), (12, 2), (12, 12), (6, 12), (6, 8), (2, 8), (2, 2)], 1, gates=[(7, 2), (8, 2)])
    assert len(out["gates"]) == 1                          # one double gate for the two cells
    assert b.name(12, 1, 2) == ex.CHAINLINK["bottom_corner"]
    assert b.name(6, 1, 8) == "air"                        # an inside corner: the runs meet at the cell's corner
    found = _checks(cfg, b, tmp_path, "good")
    for check in ("fence-corner", "fence-doubled", "fence-gap", "door-in-the-open", "door-walked-round"):
        assert check not in found, check


def test_doors_in_the_open_and_walked_round(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))   # a wall across the room
    b.clear(4, 1, 8, 4, 2, 8)
    b.put(4, 1, 8, "commercialDoorV2Grey", 0)              # in the wall
    b.clear(10, 1, 8, 11, 4, 8)
    b.put(10, 1, 8, "commercialDoorV2Grey", 0)             # with the wall cell beside it missing
    b.put(7, 1, 3, "commercialDoorV2Grey", 0)              # out in the room
    found = _checks(cfg, b, tmp_path, "doors")
    assert [tuple(c) for c in found["door-in-the-open"]["cells"]] == [(7, 1, 3)]
    assert (10, 1, 8) in [tuple(c) for c in found["door-walked-round"]["cells"]]
    assert (4, 1, 8) not in [tuple(c) for c in found["door-walked-round"]["cells"]]


def test_cramped_room(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    b = _room(Builder, paint, sx=12, sz=8)
    for x in range(2, 10):                                 # racks from wall to wall with one-cell lanes
        for z in (2, 3, 5):
            b.put(x, 1, z, "decoServerRackGrey", 0)
    g = _grid(cfg, b, tmp_path, "racks")
    stats, findings = layout.cramped_rooms(g, design._rooms_and_dressing(g)["rooms"])
    assert stats["cramped_rooms"] == 1


def test_loot_room_from_outside(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")

    def build(locked):
        b = _ground(Builder, 30, 30)
        b.fill(5, 1, 5, 24, 4, 24, "concreteShapes:cube", 0, paint(2))
        for x0, z0, x1, z1 in ((6, 6, 14, 14), (16, 6, 23, 14), (6, 16, 14, 23), (16, 16, 23, 23)):
            b.clear(x0, 1, z0, x1, 3, z1)
            b.mark_inside(x0, 1, z0, x1, 3, z1)
        for c in ((10, 1, 5), (15, 1, 10), (10, 1, 15), (19, 1, 15)):       # front door, then room to room
            b.clear(c[0], 1, c[2], c[0], 2, c[2])
            b.put(*c, "commercialDoorV2Grey", 0 if c[0] in (10, 19) else 1)
        b.clear(24, 1, 20, 24, 2, 20)                      # the loot room's back door, straight onto the lot
        b.put(24, 1, 20, "commercialDoorV2Grey", 1)
        if locked:
            b.lock(24, 1, 20)
        b.put(22, 1, 22, "cntLootChestHeroInsecureT1", 0)
        b.put(21, 1, 22, "cntAmmoPileSmall", 0)
        g = _grid(cfg, b, tmp_path, f"loot{int(locked)}")
        loot = design._loot_room(g, {})
        rooms = design._rooms_and_dressing(g)["rooms"]
        return layout.loot_from_outside(g, loot, {}, rooms)
    stats, findings = build(locked=False)
    assert stats["rooms_before_loot_from_outside"] == 0 and findings
    stats, findings = build(locked=True)
    assert not findings and stats.get("rooms_before_loot_from_outside", 99) >= 2


def test_walk_from_many_starts_and_thin_fences(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    b = _ground(Builder, 20, 20)
    ex.fence(b, [(5, 5), (14, 5), (14, 14), (5, 14), (5, 5)], 1)
    g = _grid(cfg, b, tmp_path, "yard")
    view = design._WalkView(g)
    thin, edges = layout.thin_fences(g)
    seen = f.walk(view, [(1, 1, 1), (18, 1, 18)], thin=thin, edges=edges)
    assert (10, 1, 10) not in seen and (5, 1, 7) not in seen     # the yard is closed
    assert list(seen)[:2] == [(1, 1, 1), (18, 1, 18)]
    inside = f.walk(view, (10, 1, 10), thin=thin, edges=edges)
    assert (5, 1, 7) in inside                             # a fence cell is stood in: its panel is on its outer edge
    assert (4, 1, 7) not in inside


def test_review_round_one_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    # the fence helper checks everything before it builds, and keeps gates off turns
    b = _ground(Builder)
    b.put(5, 2, 2, "concreteShapes:cube")
    out = ex.fence(b, [(2, 2), (10, 2)], 1)
    assert (5, 1, 2) not in out["cells"] and b.name(5, 2, 2) == "concreteShapes:cube"
    b = _ground(Builder)
    b.put(6, 2, 2, "concreteShapes:cube")
    with pytest.raises(ValueError):
        ex.fence(b, [(2, 2), (10, 2)], 1, gates=[(6, 2)])
    assert b.name(3, 1, 2) == "air"                        # nothing was built
    with pytest.raises(ValueError, match="turns"):
        ex.fence(_ground(Builder), [(2, 10), (10, 10), (10, 15)], 1, gates=[(9, 10), (10, 10)])
    # a locked gate in a yard fence that doesn't close is walked round
    b = _ground(Builder)
    ex.fence(b, [(2, 20), (2, 4), (20, 4), (20, 20)], 1, gates=[(10, 4)])
    gate = next(c for c in [(10, 1, 4)] if "Door" in b.name(*c))
    b.lock(*gate)
    assert "door-walked-round" in _checks(cfg, b, tmp_path, "yard")
    # a block over a panel is not headroom
    b = _ground(Builder)
    ex.fence(b, [(2, 5), (10, 5)], 1)
    b.put(4, 2, 5, "air")
    b.put(4, 2, 5, "concreteShapes:cube")
    thin, _ = layout.thin_fences(_grid(cfg, b, tmp_path, "low"))
    assert (4, 2, 5) not in thin
    # a window at the end of a wall, and an exit sign at the prefab's edge
    b = _room(Builder, paint)
    for y in (1, 2):
        b.put(0, y, 5, "woodShapes:window01", 1)
    b.put(1, 1, 5, "cntFileCabinetTallRandomLootHelper", 1)
    b.put(5, 3, 1, "signExitFrameMount", fronts_rot(f, "signExitFrameMount", "south"))
    found = _checks(cfg, b, tmp_path, "edge")
    assert "prop-in-front-of-window" in found and "exit-sign-off-doorway" in found
    # hang keeps out of a doorway's approach; exit_sign wants a door
    b = _room(Builder, paint)
    b.fill(1, 1, 14, 14, 4, 14, "concreteShapes:cube", 0, paint(2))
    b.clear(8, 1, 12, 8, 2, 12)
    b.put(8, 1, 12, "commercialDoorV2Grey", 0)
    assert not f.hang(b, 8, 2, 13, "pictureSmallRandomHelper", "north")
    with pytest.raises(ValueError, match="not a door"):
        f.exit_sign(b, (3, 1, 0), "north")


def test_loot_room_from_outside_small_and_open(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")

    def build(doorway):
        b = _ground(Builder, 30, 30)
        b.fill(5, 1, 5, 24, 4, 14, "concreteShapes:cube", 0, paint(2))
        for x0, x1 in ((6, 11), (13, 17), (19, 23)):
            b.clear(x0, 1, 6, x1, 3, 13)
            b.mark_inside(x0, 1, 6, x1, 3, 13)
        for c in ((8, 1, 5), (12, 1, 9), (18, 1, 9)):
            b.clear(c[0], 1, c[2], c[0], 2, c[2])
            b.put(*c, "commercialDoorV2Grey", 0 if c[2] == 5 else 1)
        b.clear(24, 1, 10, 24, 2, 10)                     # the loot room's back way onto the lot
        if not doorway:
            b.put(24, 1, 10, "commercialDoorV2Grey", 1)
        b.put(22, 1, 12, "cntLootChestHeroInsecureT1", 0)
        b.put(21, 1, 12, "cntAmmoPileSmall", 0)
        g = _grid(cfg, b, tmp_path, f"small{int(doorway)}")
        loot = design._loot_room(g, {})
        return layout.loot_from_outside(g, loot, {}, design._rooms_and_dressing(g)["rooms"])
    for doorway in (False, True):
        stats, findings = build(doorway)
        assert findings, doorway


def test_review_round_two_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    # the helper refuses a path that crosses itself, unknown blocks, and gates from two runs made into one
    with pytest.raises(ValueError, match="crosses"):
        ex.fence(_ground(Builder), [(2, 5), (12, 5), (12, 10), (7, 10), (7, 2)], 1)
    with pytest.raises(ValueError, match="Unknown"):
        ex.fence(_ground(Builder), [(2, 5), (12, 5)], 1, kit={**ex.CHAINLINK, "top": "noSuchBlock"})
    b = _ground(Builder)
    out = ex.fence(b, [(2, 2), (8, 2), (8, 8), (1, 8), (1, 1)], 1, gates=[(2, 2), (1, 2)])
    assert len(out["gates"]) == 2                          # two single gates, one on each run
    # an opening the helper leaves between posts is not a gap; a stub past a junction is a bad corner
    b = _ground(Builder)
    ex.fence(b, [(2, 5), (12, 5)], 1, openings=[(6, 5), (7, 5)])
    assert "fence-gap" not in _checks(cfg, b, tmp_path, "drive")
    b = _ground(Builder)
    for x in range(2, 12):
        b.put(x, 1, 5, "chainlinkFenceBottomPlain", 0)
    for z in range(3, 7):                                   # a run along x = 6's west edge, two past the line
        b.put(6, 1, z, "chainlinkFenceBottomPlain", 1)
    assert "fence-corner" in _checks(cfg, b, tmp_path, "stub")
    # a locked gate on the lot's edge in a yard open at the back is walked round
    b = _ground(Builder)
    ex.fence(b, [(4, 20), (4, 0), (20, 0), (20, 20)], 1, gates=[(10, 0)])
    b.lock(10, 1, 0)
    assert "door-walked-round" in _checks(cfg, b, tmp_path, "edgegate")
    # a cabinet against a window at the end of a partition; an exit sign at a partition's end, and a hanging one
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 6, 4, 8, "concreteShapes:cube", 0, paint(2))
    for y in (1, 2):
        b.put(6, y, 8, "woodShapes:window01", 0)
    b.put(6, 1, 9, "cntFileCabinetTallRandomLootHelper", 2)
    b.put(5, 3, 9, "signExitFrameMount", fronts_rot(f, "signExitFrameMount", "south"))
    b.put(10, 4, 4, "signExitLight", 0)
    found = _checks(cfg, b, tmp_path, "partition")
    assert "prop-in-front-of-window" in found
    assert len(found["exit-sign-off-doorway"]["cells"]) == 2


def test_review_round_three_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    # a one-cell opening between posts is meant
    b = _ground(Builder)
    ex.fence(b, [(2, 5), (12, 5)], 1, openings=[(6, 5)])
    found = _checks(cfg, b, tmp_path, "gap1")
    assert "fence-corner" not in found and "fence-gap" not in found
    # a hanging exit light over an open doorway
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    b.clear(7, 1, 8, 7, 2, 8)
    b.put(7, 3, 9, "signExitLight", 0)
    assert "exit-sign-off-doorway" not in _checks(cfg, b, tmp_path, "light")
    # a kitchen sink on a counter may go under a shop window
    b = _room(Builder, paint)
    b.put(6, 1, 1, "cntCounterHollowCabinet", 0)
    b.put(6, 2, 0, "glassBusinessBlock", 0)
    f.back_to(b, 6, 2, 1, "sinkKitchen", "south")


def test_review_round_four_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    # an opening the helper leaves beside a corner is meant
    b = _ground(Builder)
    ex.fence(b, [(2, 2), (12, 2), (12, 12), (2, 12), (2, 2)], 1, openings=[(11, 2)])
    found = _checks(cfg, b, tmp_path, "cornergap")
    assert "fence-corner" not in found and "fence-gap" not in found
    # an exit light down a one-wide corridor is not over a doorway
    b = _room(Builder, paint)
    b.fill(1, 1, 6, 14, 4, 6, "concreteShapes:cube", 0, paint(2))
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    b.put(7, 3, 7, "signExitLight", 0)
    assert "exit-sign-off-doorway" in _checks(cfg, b, tmp_path, "corridor")

    def lot(fenced, plinth):
        b = _ground(Builder, 30, 30)
        if fenced:                                         # a fence on the lot line, its gate the way in
            ex.fence(b, [(0, 0), (29, 0), (29, 29), (0, 29), (0, 0)], 1, gates=[(15, 0)])
        b.fill(5, 1, 5, 24, 4, 14, "concreteShapes:cube", 0, paint(2))
        for x0, x1 in ((6, 11), (13, 17), (19, 23)):
            b.clear(x0, 1, 6, x1, 3, 13)
            b.mark_inside(x0, 1, 6, x1, 3, 13)
        for c in ((8, 1, 5), (12, 1, 9), (18, 1, 9)):
            b.clear(c[0], 1, c[2], c[0], 2, c[2])
            b.put(*c, "commercialDoorV2Grey", 0 if c[2] == 5 else 1)
        b.clear(24, 1, 10, 24, 2, 10)                     # an unlocked back door into the loot room, round the side
        b.put(24, 1, 10, "commercialDoorV2Grey", 1)
        y = 1
        if plinth:
            b.put(22, 1, 12, "concreteShapes:cube")
            y = 2
        b.put(22, y, 12, "cntLootChestHeroInsecureT1", 0)
        b.put(21, 1, 12, "cntAmmoPileSmall", 0)
        g = _grid(cfg, b, tmp_path, f"lot{int(fenced)}{int(plinth)}")
        return layout.loot_from_outside(g, design._loot_room(g, {}), {}, design._rooms_and_dressing(g)["rooms"])
    for fenced, plinth in ((True, False), (False, True)):
        stats, findings = lot(fenced, plinth)
        assert findings and stats["loot_room_reached_past_rooms"] == 0, (fenced, plinth)


def test_review_round_five_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    # a two-cell drive beside a corner
    b = _ground(Builder)
    ex.fence(b, [(2, 2), (12, 2), (12, 12), (2, 12), (2, 2)], 1, openings=[(10, 2), (11, 2)])
    assert "fence-gap" not in _checks(cfg, b, tmp_path, "drive2")
    # an exit light over a two-wide doorway
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    b.clear(7, 1, 8, 8, 2, 8)
    b.put(7, 3, 9, "signExitLight", 0)
    assert "exit-sign-off-doorway" not in _checks(cfg, b, tmp_path, "wide")
    # a clock over a base cabinet is counted from the room's floor
    b = _room(Builder, paint)
    b.put(5, 1, 14, "cntCabinetBottomRandomLootHelper", fronts_rot(f, "cntCabinetBottomRandomLootHelper", "north"))
    assert f.height_above_floor(b, 5, 3, 14) == 2
    b.put(5, 3, 14, "wallClock", fronts_rot(f, "wallClock", "north"))
    assert "clock-too-low" not in _checks(cfg, b, tmp_path, "cabinet")


def test_review_round_six_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    b = _room(Builder, paint)
    for y in (1, 2):
        b.put(5, y, 0, "woodShapes:window01", 0)
    b.put(5, 1, 1, "tvSmallStand1x1", 0)                   # class Light, but a TV
    assert "prop-in-front-of-window" in _checks(cfg, b, tmp_path, "tv")
    with pytest.raises(ValueError, match="not on the fence path"):
        ex.fence(_ground(Builder), [(2, 2), (12, 2)], 1, gates=[(6, 5)])
    assert f.walk(b, []) == {}
    b = _room(Builder, paint)
    b.put(5, 2, 0, "woodShapes:window01", 0)               # a window over the desk
    b.put(5, 1, 1, "cntDeskMetalGreyRandomLootHelper", 0)
    b.put(5, 2, 1, "decoComputerMonitorKeyboardMouse", 0)  # on the desk under the window: fine
    assert "prop-in-front-of-window" not in _checks(cfg, b, tmp_path, "desk")


def test_review_round_seven_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    with pytest.raises(ValueError, match="inside corner"):
        ex.fence(_ground(Builder), [(2, 2), (12, 2), (12, 12), (6, 12), (6, 8), (2, 8), (2, 2)], 1, openings=[(6, 9)])
    assert lot_size_problem("gateway, nocheckpoint", 48, 58)[0] == "error"
    b = _room(Builder, paint)
    b.put(5, 2, 0, "woodShapes:window01", 0)
    b.put(5, 1, 1, "cntDeskMetalGreyRandomLootHelper", 0)
    f.face(b, 5, 2, 1, "decoComputerMonitorKeyboardMouse", "north")    # a monitor on the desk under the window
    b.put(5, 2, 1, "air")
    b.put(5, 2, 1, "tvSmallStand1x1", 0)                   # but a TV there blocks it
    assert "prop-in-front-of-window" in _checks(cfg, b, tmp_path, "tvdesk")


def test_review_round_eight_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    with pytest.raises(ValueError, match="inside corner"):
        ex.fence(_ground(Builder), [(2, 2), (12, 2), (12, 12), (6, 12), (6, 8), (2, 8), (2, 2)], 1, openings=[(6, 8)])


def test_review_round_nine_cases(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    b = _room(Builder, paint)
    b.put(5, 1, 14, "officeDesk", 0)
    assert f.height_above_floor(b, 5, 3, 14) == 2          # a desk isn't the floor


# ---- second in-game walk (Off the Map 2.1.0) ------------------------------------------------------------------------

def test_single_doors_side_by_side_and_double_doors(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    b = _room(Builder, paint)
    b.clear(6, 1, 0, 7, 2, 0)
    for x in (6, 7):
        b.put(x, 1, 0, "commercialDoorV2Grey", 0)          # two singles in one doorway
    assert "doors-side-by-side" in _checks(cfg, b, tmp_path, "pair")
    assert f.double_of(b, "commercialDoorV2Grey") == "commercialDoorDoubleV2Grey"
    assert f.double_of(b, "interiorDoorOldOak") == "interiorDoorOldDoubleOak"
    assert f.double_of(b, "oldWoodDoor") == "oldWoodDoorDouble"
    assert f.double_of(b, "exteriorScreenDoor") is None
    par = f.double_door(b, (6, 0), (7, 0), 1, "commercialDoorV2Grey", locked=True)
    assert b.name(*par) == "commercialDoorDoubleV2Grey"
    assert {(c[0], c[2]) for c in b.other_cells(*par, b.name(*par), b.rot(*par)) if c[1] == 1} | {(par[0], par[2])} == {(6, 0), (7, 0)}
    assert "doors-side-by-side" not in _checks(cfg, b, tmp_path, "double")
    with pytest.raises(ValueError):
        f.double_door(b, (2, 0), (4, 0), 1, "commercialDoorV2Grey")      # not side by side


def test_props_hung_on_doors_and_furniture_in_the_way(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))   # a wall across the room with two doors
    for x in (4, 10):
        b.clear(x, 1, 8, x, 2, 8)
        b.put(x, 1, 8, "commercialDoorV2Grey", 0)
    b.put(4, 2, 9, "candleWallLight", fronts_rot(f, "candleWallLight", "south"))   # hung on the door
    b.put(10, 1, 7, "cntFileCabinetTallRandomLootHelper", 0)                     # standing in the way
    found = _checks(cfg, b, tmp_path, "atdoor")
    assert [tuple(c) for c in found["prop-hung-on-door"]["cells"]] == [(4, 2, 9)]
    assert [tuple(c) for c in found["furniture-at-door"]["cells"]] == [(10, 1, 7)]
    b.lock(10, 1, 8)                                       # a locked door: shut off on purpose
    assert "furniture-at-door" not in _checks(cfg, b, tmp_path, "locked")

    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    b.clear(4, 1, 8, 4, 2, 8)
    b.put(4, 1, 8, "commercialDoorV2Grey", 0)
    with pytest.raises(ValueError, match="door"):
        f.back_to(b, 4, 2, 9, "tvSmallWall1x1", "south")
    with pytest.raises(ValueError, match="in the way through the door"):
        f.back_to(b, 4, 2, 9, "candleWallLight", "south")
    with pytest.raises(ValueError, match="in the way through the door"):
        f.back_to(b, 4, 1, 7, "cntFileCabinetTallRandomLootHelper", "north")
    f.back_to(b, 6, 1, 9, "cntFileCabinetTallRandomLootHelper", "south")   # beside the door's way is fine


def test_rails_over_a_flat_plate_float(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d
    import shapes
    b = _room(Builder, paint)
    for x in range(3, 7):
        d.put_toward(b, x, 1, 5, "woodShapes:plate", "bottom")                      # a mat
        b.put(x, 2, 5, f.RAIL_ONLY, shapes.rot_edges(f.RAIL_ONLY, {"south"}))      # ropes a block over it
    assert f.flat_on_floor(b, 3, 1, 5) and f.kind(b, 3, 1, 5) == "catwalk"
    assert "on-flat-plate" in _checks(cfg, b, tmp_path, "mat")

    b = _room(Builder, paint)
    for x in range(3, 7):
        b.put(x, 1, 5, "woodShapes:cube", 0)                                        # a platform a block high
        b.put(x, 2, 5, f.RAIL_ONLY, shapes.rot_edges(f.RAIL_ONLY, {"south"}))
    assert "on-flat-plate" not in _checks(cfg, b, tmp_path, "platform")


def test_walker_steps_onto_a_flat_plate(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d
    b = _room(Builder, paint, sx=10, sz=6)
    b.fill(5, 1, 1, 5, 4, 4, "concreteShapes:cube", 0, paint(2))      # a wall with a door in it
    b.clear(5, 1, 2, 5, 2, 2)
    b.put(5, 1, 2, "commercialDoorV2Grey", 1)
    for x in range(6, 9):                                              # the far side's floor is a roof's surface plates
        for z in range(1, 5):
            d.put_toward(b, x, 1, z, "concreteShapes:plate", "bottom")
    seen = f.walk(b, (2, 1, 2))
    assert (7, 1, 2) in seen                                           # through the door and on along the plates


def _bathroom(Builder, paint, depth, fixtures):
    b = _room(Builder, paint, sx=10, sz=10)
    z1 = 1 + depth
    b.fill(1, 1, z1, 3, 4, z1, "concreteShapes:cube", 0, paint(2))   # the bathroom's wall, x 1..2 inside, door at x 3
    b.fill(3, 1, 1, 3, 4, z1, "concreteShapes:cube", 0, paint(2))
    b.clear(3, 1, 1, 3, 2, 1)
    b.put(3, 1, 1, "interiorHouseDoorWhite", 1)
    for (x, z), name in fixtures.items():
        b.put(x, 1, z, name, 0)
    return b


def test_bathroom_with_no_floor(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    b = _bathroom(Builder, paint, 2, {(1, 1): "utilitySink", (2, 1): "cntToilet03", (1, 2): "cntToilet03",
                                      (2, 2): "utilitySink"})
    assert "bathroom-no-floor" in _checks(cfg, b, tmp_path, "tiny")
    b = _bathroom(Builder, paint, 3, {(1, 1): "utilitySink", (1, 3): "cntToilet03", (2, 3): "utilitySink"})
    assert "bathroom-no-floor" not in _checks(cfg, b, tmp_path, "roomy")
    b = _bathroom(Builder, paint, 1, {(2, 1): "cntToilet03"})          # a toilet closet: vanilla's own
    b.fill(1, 1, 1, 1, 4, 1, "concreteShapes:cube", 0, paint(2))
    assert "bathroom-no-floor" not in _checks(cfg, b, tmp_path, "closet")


def test_window_glazing(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    b = _room(Builder, paint)
    for x in range(3, 9):
        for y in (1, 2):
            b.put(x, y, 0, "glassBusinessBlock" if x < 6 else "woodShapes:window01", 0)
    found = _checks(cfg, b, tmp_path, "mixed")
    assert "window-mixed-glazing" in found and "glass-cube-windows" in found
    b = _room(Builder, paint)
    for x in range(3, 9):
        for y in (1, 2):
            b.put(x, y, 0, "woodShapes:window01", 0)
        b.put(x, 1, 5, "woodShapes:cube", 0)
        b.put(x, 2, 5, "glassBusinessBlock", 0)                       # a display case on a counter
    found = _checks(cfg, b, tmp_path, "panes")
    assert "window-mixed-glazing" not in found and "glass-cube-windows" not in found


def test_cramped_room_of_solid_shelving(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    b = _room(Builder, paint, sx=12, sz=8)
    for x in range(2, 10):                                 # shelf blocks two high, wall to wall, one-cell lanes
        for z in (2, 3, 5):
            for y in (1, 2):
                d.put_toward(b, x, y, z, "woodShapes:cubeHalfBookshelfTriple", "north")
    g = _grid(cfg, b, tmp_path, "shelves")
    stats, findings = layout.cramped_rooms(g, design._rooms_and_dressing(g)["rooms"])
    assert stats["cramped_rooms"] == 1


def test_walk2_review_round_one(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")

    # a marked room reaching the prefab's far edge: the shelving flood stays in bounds
    b = Builder(10, 8, 10)
    b.props = [("PrefabSize", "10, 8, 10"), ("YOffset", "0")]
    b.fill(0, 0, 0, 9, 0, 9, "concreteShapes:cube", 0, paint(2))
    b.mark_inside(0, 1, 0, 9, 5, 9)
    g = _grid(cfg, b, tmp_path, "edge")
    layout.cramped_rooms(g, design._rooms_and_dressing(g)["rooms"])

    # double_door checks the whole opening before clearing, and can be placed again over itself
    b = _room(Builder, paint)
    b.put(6, 9, 0, "concreteShapes:cube", 0)
    with pytest.raises(ValueError):
        f.double_door(b, (6, 0), (7, 0), 9, "commercialDoorV2Grey")      # its top half would be outside
    assert b.name(6, 9, 0) == "concreteShapes:cube"
    f.double_door(b, (6, 0), (7, 0), 1, "commercialDoorV2Grey")
    f.double_door(b, (6, 0), (7, 0), 1, "commercialDoorV2Grey")

    # a plate laid in the head cell is a ceiling; a fall through a false floor lands on a plate
    b = _room(Builder, paint, sx=10, sz=6)
    b.fill(5, 1, 1, 5, 4, 4, "concreteShapes:cube", 0, paint(2))
    b.clear(5, 1, 2, 5, 2, 2)
    d.put_toward(b, 5, 2, 2, "concreteShapes:plate", "bottom")
    assert (7, 1, 2) not in f.walk(b, (2, 1, 2))
    b = _room(Builder, paint, sx=8, sz=8)
    b.fill(1, 1, 1, 6, 3, 6, "concreteShapes:cube", 0, paint(2))     # a raised floor, its top at y 3
    b.clear(3, 1, 3, 3, 2, 3)                                         # a shaft under a false floor block
    d.put_toward(b, 3, 2, 3, "concreteShapes:plate", "bottom")        # with a plate across it halfway down
    b.put(3, 3, 3, "looseConcreteTrapCube", 0)
    seen = f.walk(b, (2, 4, 3))
    assert (3, 2, 3) in seen and (3, 1, 3) not in seen

    # door checks: a gated (locked, switch-opened) door still needs its way clear; a candle on a stall door counts;
    # two singles beside a double count; a table candle on a shelf is not hung on the door; a TV on a stand is furniture
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    for x in (2, 6):
        b.clear(x, 1, 8, x, 2, 8)
    b.put(2, 1, 8, "commercialDoorV2Grey", 0)
    f.gated_door(b, (2, 1, 8), (4, 2, 7), "north", 1, "powerSwitch01")
    b.put(2, 1, 7, "cntFileCabinetTallRandomLootHelper", 0)
    b.put(6, 1, 8, "bathroomStallDoor", 0)
    b.put(6, 2, 9, "candleWallLight", fronts_rot(f, "candleWallLight", "south"))
    b.clear(9, 1, 8, 12, 2, 8)
    f.double_door(b, (9, 8), (10, 8), 1, "commercialDoorV2Grey")
    for x in (11, 12):
        b.put(x, 1, 8, "commercialDoorV2Grey", 0)
    b.put(10, 1, 9, "tvSmallStand1x1", fronts_rot(f, "tvSmallStand1x1", "north"))
    found = _checks(cfg, b, tmp_path, "doors2")
    assert (2, 1, 7) in [tuple(c) for c in found["furniture-at-door"]["cells"]]
    assert (10, 1, 9) in [tuple(c) for c in found["furniture-at-door"]["cells"]]
    assert (6, 2, 9) in [tuple(c) for c in found["prop-hung-on-door"]["cells"]]
    assert "doors-side-by-side" in found

    # a baluster rail over a mat floats; a claw-foot tub, a toilet and a pedestal sink filling a 2x2 bathroom
    b = _room(Builder, paint)
    d.put_toward(b, 3, 1, 5, "woodShapes:plate", "bottom")
    b.put(3, 2, 5, "woodShapes:balusterRail01", 0)
    assert "on-flat-plate" in _checks(cfg, b, tmp_path, "baluster")
    b = _bathroom(Builder, paint, 2, {(1, 1): "pedestalSink", (2, 1): "cntToilet03"})
    f.covered_cells(b, 1, 1, 2, "decoClawFootBathTub", 0)
    for rot in range(4):
        cells = {(c[0], c[2]) for c in f.covered_cells(b, 1, 1, 2, "decoClawFootBathTub", rot) if c[1] == 1}
        if cells == {(1, 2), (2, 2)}:
            b.put(1, 1, 2, "decoClawFootBathTub", rot)
            break
        cells = {(c[0], c[2]) for c in f.covered_cells(b, 2, 1, 2, "decoClawFootBathTub", rot) if c[1] == 1}
        if cells == {(1, 2), (2, 2)}:
            b.put(2, 1, 2, "decoClawFootBathTub", rot)
            break
    assert "bathroom-no-floor" in _checks(cfg, b, tmp_path, "clawfoot")

    # glass: a display cube just inside a framed window, and a two-high display case, are not wall glazing
    b = _room(Builder, paint)
    for y in (1, 2):
        b.put(5, y, 0, "woodShapes:window01", 0)
    b.put(5, 1, 1, "woodShapes:cube", 0)
    b.put(5, 2, 1, "glassBusinessBlock", 0)
    for x in range(3, 9):
        b.put(x, 1, 6, "woodShapes:cube", 0)
        for y in (2, 3):
            b.put(x, y, 6, "glassBusinessBlock", 0)
    found = _checks(cfg, b, tmp_path, "display")
    assert "window-mixed-glazing" not in found and "glass-cube-windows" not in found


def test_walk2_review_round_two(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d

    # a locked leaf beside an open one: furniture in front of the open one still counts
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    b.clear(6, 1, 8, 7, 2, 8)
    for x in (6, 7):
        b.put(x, 1, 8, "commercialDoorV2Grey", 0)
    b.lock(6, 1, 8)
    b.put(7, 1, 7, "cntFileCabinetTallRandomLootHelper", 0)
    assert (7, 1, 7) in [tuple(c) for c in _checks(cfg, b, tmp_path, "halflocked")["furniture-at-door"]["cells"]]

    # double_door keeps a switch's wiring and won't clear a block reaching outside the opening
    b = _room(Builder, paint)
    b.clear(6, 1, 0, 9, 2, 0)
    b.put(6, 1, 0, "commercialDoorV2Grey", 0)
    b.put(7, 1, 0, "commercialDoorV2Grey", 0)
    f.gated_door(b, (6, 1, 0), (5, 2, 1), "south", 1, "powerSwitch01")
    par = f.double_door(b, (6, 0), (7, 0), 1, "commercialDoorV2Grey", locked=True)
    assert par in b.triggers and all(c == par or c not in b.triggers for c in ((6, 1, 0), (7, 1, 0)))
    with pytest.raises(ValueError, match="reaches outside"):
        f.double_door(b, (7, 0), (8, 0), 1, "commercialDoorV2Grey")
    assert b.name(*par) == "commercialDoorDoubleV2Grey"

    # a porch light hung on a door counts; a desk photo on a counter is not hung on anything
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    for x in (4, 10):
        b.clear(x, 1, 8, x, 2, 8)
        b.put(x, 1, 8, "commercialDoorV2Grey", 0)
    b.put(4, 2, 9, "lightPorchBlack", fronts_rot(f, "lightPorchBlack", "south"))
    b.put(10, 1, 9, "woodShapes:cube", 0)
    b.put(10, 2, 9, "pictureDeskFrameBigFam", 0)
    found = _checks(cfg, b, tmp_path, "porch")
    assert [tuple(c) for c in found["prop-hung-on-door"]["cells"]] == [(4, 2, 9)]

    # glass: a display case under a low ceiling is not a window; a storefront's lower row of cubes between jambs is
    b = _room(Builder, paint)
    for x in range(3, 9):
        b.put(x, 1, 6, "woodShapes:cube", 0)
        b.put(x, 2, 6, "glassBusinessBlock", 0)
        b.put(x, 3, 6, "woodShapes:cube", 0)                          # a soffit right over it
    assert "glass-cube-windows" not in _checks(cfg, b, tmp_path, "lowceiling")
    b = _room(Builder, paint)
    for x in range(3, 10):
        b.put(x, 1, 0, "glassBusinessBlock", 0)                       # the lower row, panes above gone
        b.clear(x, 2, 0, x, 2, 0)
    b.put(10, 1, 0, "woodShapes:window01", 0)
    found = _checks(cfg, b, tmp_path, "storefront")
    assert "glass-cube-windows" in found and "window-mixed-glazing" in found

    # door-walked-round won't step up under a plate laid in the head cell
    layout = importlib.import_module("sdtdkit.poi.layout")
    b = _room(Builder, paint, sx=12, sz=10)
    b.fill(1, 1, 5, 10, 4, 5, "concreteShapes:cube", 0, paint(2))      # a wall with a door
    b.clear(4, 1, 5, 4, 2, 5)
    b.put(4, 1, 5, "commercialDoorV2Grey", 0)
    b.clear(6, 2, 5, 6, 3, 5)                                          # a raised gap beside it, one up
    for z in (4, 6):
        b.put(6, 1, z, "concreteShapes:cube", 0)
        d.put_toward(b, 6, 3, z, "concreteShapes:plate", "bottom")     # low plates over the step-up
    g = _grid(cfg, b, tmp_path, "platehead")
    stats, _ = layout.doors_walked_round(g)
    assert stats["doors_walked_round"] == 0


def test_glass_roof_is_not_a_window(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    b = _room(Builder, paint)
    b.fill(1, 5, 1, 14, 5, 14, "steelShapes:cube", 0)                 # beams over the room, glass between them
    for x in range(2, 14):
        for z in range(2, 14):
            if x % 4 and z % 4:
                b.put(x, 5, z, "glassBusinessBlock", 0)
    assert "glass-cube-windows" not in _checks(cfg, b, tmp_path, "glassroof")


def test_walk2_review_round_three(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d

    # two singles wired to different switches can't become one double
    b = _room(Builder, paint)
    b.clear(6, 1, 0, 7, 2, 0)
    for x, ch in ((6, 1), (7, 2)):
        b.put(x, 1, 0, "commercialDoorV2Grey", 0)
        f.gated_door(b, (x, 1, 0), (x - 3, 2, 1), "south", ch, "powerSwitch01")
    with pytest.raises(ValueError, match="different controls"):
        f.double_door(b, (6, 0), (7, 0), 1, "commercialDoorV2Grey")
    assert (6, 1, 0) in b.triggers and (7, 1, 0) in b.triggers

    # a person door beside a roll-up door still needs its way clear; a medicine cabinet hung on a door counts
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    b.clear(4, 1, 8, 4, 2, 8)
    b.put(4, 1, 8, "cntMedicineCabinetClosed", 0)
    b.clear(4, 1, 8, 4, 2, 8)
    b.put(4, 1, 8, "commercialDoorV2Grey", 0)
    b.put(4, 2, 9, "cntMedicineCabinetClosed", fronts_rot(f, "cntMedicineCabinetClosed", "south"))
    found = _checks(cfg, b, tmp_path, "medicine")
    assert (4, 2, 9) in [tuple(c) for c in found["prop-hung-on-door"]["cells"]]

    # a bath mat in the one clear cell is still floor
    b = _bathroom(Builder, paint, 2, {(1, 1): "utilitySink", (1, 2): "cntToilet03", (2, 2): "utilitySink"})
    d.put_toward(b, 2, 1, 1, "woodShapes:plate", "bottom")
    assert "bathroom-no-floor" not in _checks(cfg, b, tmp_path, "bathmat")

    # a shop bay of glass cubes ending at a glass door is a window; a skylight on the top layer is not
    b = _room(Builder, paint)
    for x in range(3, 9):
        for y in (1, 2):
            b.put(x, y, 0, "glassBusinessBlock", 0)
    b.clear(9, 1, 0, 10, 2, 0)
    f.double_door(b, (9, 0), (10, 0), 1, "commercialGlassDoor")
    assert "glass-cube-windows" in _checks(cfg, b, tmp_path, "glassdoor")
    b = Builder(10, 6, 10)
    b.props = [("PrefabSize", "10, 6, 10"), ("YOffset", "0")]
    b.fill(0, 0, 0, 9, 0, 9, "concreteShapes:cube", 0, paint(2))
    b.fill(0, 5, 0, 9, 5, 9, "concreteShapes:cube", 0, paint(2))     # the roof is the top layer
    for x in range(3, 6):
        for z in range(3, 5):
            b.put(x, 5, z, "glassBusinessBlock", 0)
    assert "glass-cube-windows" not in _checks(cfg, b, tmp_path, "toplight")


def test_cramped_rooms_found_over_their_shelving(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    # an 8x7 room with three wall-to-wall rows of two-high block shelves: every aisle is under 16 cells (#36)
    b = _room(Builder, paint, sx=10, sz=9)
    for z in (2, 4, 6):
        for x in range(1, 9):
            for y in (1, 2):
                d.put_toward(b, x, y, z, "woodShapes:cubeHalfBookshelfTriple", "north")
    b.put(1, 1, 1, "cntFileCabinetTallRandomLootHelper", 0)            # so the floor level is a room at all
    g = _grid(cfg, b, tmp_path, "aisles")
    assert layout.cramped_rooms(g, [{"y": 1}])[0]["cramped_rooms"] == 1
    # a room two cells high with one-high block shelving in rows (#37)
    b = _room(Builder, paint, sx=12, sz=9)
    b.fill(1, 3, 1, 10, 3, 7, "concreteShapes:cube", 0, paint(2))     # the ceiling over y 1..2
    for z in (2, 3, 5, 6):
        for x in range(2, 10):
            b.put(x, 1, z, "woodShapes:cube", 0)
    g = _grid(cfg, b, tmp_path, "lowroom")
    assert layout.cramped_rooms(g, [{"y": 1}])[0]["cramped_rooms"] == 1
    # an open room with a few shelves is fine
    b = _room(Builder, paint, sx=12, sz=10)
    for x in (3, 4, 7, 8):
        for y in (1, 2):
            d.put_toward(b, x, y, 5, "woodShapes:cubeHalfBookshelfTriple", "north")
    g = _grid(cfg, b, tmp_path, "open")
    assert layout.cramped_rooms(g, [{"y": 1}])[0]["cramped_rooms"] == 0


def test_glazing_corners_uprights_and_tall_door_hangings(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    # a two-high bay of glass cubes turning a corner into framed panes (#38)
    b = _room(Builder, paint, sx=16, sz=16)
    for y in (1, 2):
        for x in range(4, 11):
            b.put(x, y, 0, "glassBusinessBlock", 0)
        b.put(11, y, 0, "air")
    b.fill(11, 1, 0, 15, 4, 0, "air")
    for y in (1, 2):
        b.put(11, y, 0, "glassBusinessBlock", 0)
        for z in range(1, 5):
            b.put(11, y, z, "woodShapes:window01", 1)
    b.fill(11, 1, 5, 11, 4, 5, "concreteShapes:cube", 0, paint(2))   # the side wall the panes run into
    found = _checks(cfg, b, tmp_path, "corner")
    assert "glass-cube-windows" in found and "window-mixed-glazing" in found
    # a two-row display case on a counter with solid uprights at both ends (#37)
    b = _room(Builder, paint)
    for x in range(3, 11):
        b.put(x, 1, 6, "woodShapes:cube", 0)
    for x in (3, 10):
        b.fill(x, 2, 6, x, 3, 6, "woodShapes:cube", 0)
    for x in range(4, 10):
        for y in (2, 3):
            b.put(x, y, 6, "glassBusinessBlock", 0)
    assert "glass-cube-windows" not in _checks(cfg, b, tmp_path, "uprights")
    # a light hung on the third row of a three-high roll-up door (#37)
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 5, 8, "concreteShapes:cube", 0, paint(2))
    b.clear(5, 1, 8, 7, 3, 8)
    b.put(6, 1, 8, "rollUpDoor3x3Grey", 0)
    b.put(6, 3, 9, "lightPorchBlack", fronts_rot(f, "lightPorchBlack", "south"))
    assert (6, 3, 9) in [tuple(c) for c in _checks(cfg, b, tmp_path, "rollup")["prop-hung-on-door"]["cells"]]


def test_one_wide_glass_window_between_jambs(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    b = _room(Builder, paint)
    for x in (3, 5, 7, 9, 11, 13):                         # six one-wide glass-cube windows in the wall
        b.put(x, 2, 0, "glassBusinessBlock", 0)
    assert "glass-cube-windows" in _checks(cfg, b, tmp_path, "slits")


def test_plate_catwalk_bypass_and_urinal_rooms(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d
    layout = importlib.import_module("sdtdkit.poi.layout")
    # a catwalk of steel plates over open air, crossing a wall through a door with a gap beside it (#38)
    b = _room(Builder, paint, sx=12, sz=12, sy=10)
    for x in range(12):
        for z in range(12):
            if x in (0, 11) or z in (0, 11):
                b.fill(x, 5, z, x, 8, z, "concreteShapes:cube", 0, paint(2))
    b.mark_inside(1, 1, 1, 10, 8, 10)
    for x in range(3, 8):
        for z in range(1, 11):
            d.put_toward(b, x, 4, z, "steelShapes:plate", "bottom")
    b.fill(1, 1, 6, 10, 8, 6, "concreteShapes:cube", 0, paint(2))
    b.clear(4, 4, 6, 4, 5, 6)
    b.put(4, 4, 6, "commercialDoorV2Grey", 0)
    b.clear(6, 4, 6, 6, 5, 6)                              # the gap beside it
    d.put_toward(b, 6, 4, 6, "steelShapes:plate", "bottom")
    g = _grid(cfg, b, tmp_path, "catwalk")
    stats, _ = layout.doors_walked_round(g)
    assert stats["doors_walked_round"] == 1
    # a restroom filled wall to wall with urinals and sinks (#38)
    b = _bathroom(Builder, paint, 2, {(1, 1): "urinalCommercialMounted", (2, 1): "urinalCommercialMounted",
                                      (1, 2): "pedestalSink", (2, 2): "pedestalSink"})
    assert "bathroom-no-floor" in _checks(cfg, b, tmp_path, "urinals")


def test_walk_gaps_review_round_one(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    # the #36 room through poi design's own floor levels, and three-high shelving in a tall room
    for high, name in ((2, "aisles2"), (3, "aisles3")):
        b = _room(Builder, paint, sx=10, sz=9)
        b.fill(0, 5, 0, 9, 6, 8, "air")
        for x in range(10):
            for z in range(9):
                if x in (0, 9) or z in (0, 8):
                    b.fill(x, 5, z, x, 6, z, "concreteShapes:cube", 0, paint(2))
        b.mark_inside(1, 1, 1, 8, 6, 7)
        for z in (2, 4, 6):
            for x in range(1, 9):
                for y in range(1, 1 + high):
                    d.put_toward(b, x, y, z, "woodShapes:cubeHalfBookshelfTriple", "north")
        g = _grid(cfg, b, tmp_path, name)
        dd = design._rooms_and_dressing(g)
        assert layout.cramped_rooms(g, dd["rooms"], dd["_levels"])[0]["cramped_rooms"] == 1, name
    # a wraparound display case on a counter: no wall, no window
    b = _room(Builder, paint)
    for x in range(3, 10):
        for z in range(6, 9):
            if z == 6 or x in (3, 9):
                b.put(x, 1, z, "woodShapes:cube", 0)
                for y in (2, 3):
                    b.put(x, y, z, "glassBusinessBlock", 0)
    assert "glass-cube-windows" not in _checks(cfg, b, tmp_path, "wrapcase")


def test_walk_gaps_review_round_two(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")

    def cramped(b, name):
        g = _grid(cfg, b, tmp_path, name)
        dd = design._rooms_and_dressing(g)
        return layout.cramped_rooms(g, dd["rooms"], dd["_levels"])[0]["cramped_rooms"]

    # a cramped server room beside an empty one, two storeys: the air upstairs doesn't join them
    b = _room(Builder, paint, sx=20, sz=7, sy=10)
    b.fill(1, 3, 1, 18, 3, 5, "concreteShapes:cube", 0, paint(2))      # the ceiling over y 1..2, a floor for upstairs
    for x in range(20):
        for z in (0, 6):
            b.fill(x, 4, z, x, 6, z, "concreteShapes:cube", 0, paint(2))
    for z in range(7):
        for x in (0, 19):
            b.fill(x, 4, z, x, 6, z, "concreteShapes:cube", 0, paint(2))
    b.mark_inside(1, 1, 1, 18, 6, 5)
    b.fill(10, 1, 1, 10, 2, 5, "concreteShapes:cube", 0, paint(2))     # the wall between the two rooms
    for x in range(2, 9):
        for z in (2, 4):
            b.put(x, 1, z, "decoServerRackGrey", 0)
    assert cramped(b, "twostorey") == 1
    # rows of racks on one-high plinths in a tall room
    b = _room(Builder, paint, sx=12, sz=8)
    for x in range(2, 10):
        for z in (2, 3, 5):
            b.put(x, 1, z, "concreteShapes:cube", 0, paint(2))
            b.put(x, 2, z, "decoServerRackGrey", 0)
    assert cramped(b, "plinths") == 1
    # a two-high glass-cube front turning a corner with a one-pane return to the side wall
    b = _room(Builder, paint, sx=16, sz=16)
    b.fill(11, 1, 0, 15, 4, 0, "air")
    for y in (1, 2):
        for x in range(4, 12):
            b.put(x, y, 0, "glassBusinessBlock", 0)
        b.put(11, y, 1, "woodShapes:window01", 1)
    b.fill(11, 1, 2, 11, 4, 2, "concreteShapes:cube", 0, paint(2))
    found = _checks(cfg, b, tmp_path, "shortreturn")
    assert "glass-cube-windows" in found and "window-mixed-glazing" in found


def test_spaces_at_the_top_of_the_prefab(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    b = Builder(8, 4, 8)                                     # a top storey: floor at y 2, a step on it, sky at y 3
    b.props = [("PrefabSize", "8, 4, 8"), ("YOffset", "0")]
    b.fill(0, 0, 0, 7, 1, 7, "concreteShapes:cube", 0, paint(2))
    b.put(4, 2, 4, "concreteShapes:cube", 0, paint(2))
    b.mark_inside(0, 2, 0, 7, 3, 7)
    layout._spaces(_grid(cfg, b, tmp_path, "topstorey"), 2)


def _cramped(cfg, b, tmp_path, name):
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    g = _grid(cfg, b, tmp_path, name)
    dd = design._rooms_and_dressing(g)
    return layout.cramped_rooms(g, dd["rooms"], dd["_levels"])[0]["cramped_rooms"]


def test_one_high_shelving_with_headroom(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    # three rows of one-high block shelving with headroom over them: you can step onto it, but it's shelving
    b = _room(Builder, paint, sx=10, sz=9)
    for z in (2, 4, 6):
        for x in range(1, 9):
            b.put(x, 1, z, "woodShapes:cube", 0)
    assert _cramped(cfg, b, tmp_path, "lowshelves") == 1


def test_low_room_beside_a_double_height_hall(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    # a double-height hall beside a low server room whose ceiling is open to the hall above it
    b = _room(Builder, paint, sx=20, sz=7, sy=10)
    for x in range(20):
        for z in range(7):
            if x in (0, 19) or z in (0, 6):
                b.fill(x, 5, z, x, 7, z, "concreteShapes:cube", 0, paint(2))
    b.mark_inside(1, 1, 1, 18, 7, 5)
    b.fill(10, 3, 1, 18, 3, 5, "concreteShapes:cube", 0, paint(2))     # the server room's ceiling, y 1..2 under it
    b.fill(9, 1, 1, 9, 2, 5, "concreteShapes:cube", 0, paint(2))       # its wall to the hall (x 1..8, first)
    for x in range(11, 18):
        for z in (2, 4):
            b.put(x, 1, z, "decoServerRackGrey", 0)
    assert _cramped(cfg, b, tmp_path, "mezzanine") == 1


def test_three_sided_glazed_bay(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    # a three-sided glazed bay: glass-cube wings, framed panes across the front, the wall's jambs at both ends
    b = _room(Builder, paint, sx=16, sz=16)
    for y in (1, 2):
        for z in (1, 2, 3):
            b.put(3, y, z, "glassBusinessBlock", 0)
            b.put(9, y, z, "glassBusinessBlock", 0)
        for x in range(4, 9):
            b.put(x, y, 3, "woodShapes:window01", 0)
    found = _checks(cfg, b, tmp_path, "bay")
    assert "window-mixed-glazing" in found and len(found["glass-cube-windows"]["cells"]) == 12


def test_issue_40_review_round_one(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    import details as d
    # back-to-back one-high bookshelves, three double rows with one-cell aisles
    b = _room(Builder, paint, sx=12, sz=12)
    for z0 in (2, 5, 8):
        for x in range(1, 11):
            d.put_toward(b, x, 1, z0, "woodShapes:cubeHalfBookshelfTriple", "south")
            d.put_toward(b, x, 1, z0 + 1, "woodShapes:cubeHalfBookshelfTriple", "north")
    assert _cramped(cfg, b, tmp_path, "backtoback") == 1
    # racks on one-high plinths with a two-wide landing touching the ends of the rows
    b = _room(Builder, paint, sx=14, sz=8)
    for x in range(10, 12):
        for z in range(1, 7):
            b.put(x, 1, z, "concreteShapes:cube", 0, paint(2))     # the landing
    for x in range(2, 10):
        for z in (2, 3, 5):
            b.put(x, 1, z, "concreteShapes:cube", 0, paint(2))
            b.put(x, 2, z, "decoServerRackGrey", 0)
    assert _cramped(cfg, b, tmp_path, "landing") == 1
    # a freestanding display case looping round to one column: no window
    b = _room(Builder, paint, sx=16, sz=16)
    b.fill(3, 1, 9, 3, 4, 9, "concreteShapes:cube", 0, paint(2))     # a column
    for y in (2, 3):
        for x in range(4, 10):
            for z in (6, 9):
                b.put(x, y, z, "glassBusinessBlock", 0)
        for z in (7, 8):
            b.put(9, y, z, "glassBusinessBlock", 0)
            b.put(4, y, z, "glassBusinessBlock", 0)
    for x in range(4, 10):
        for z in range(6, 10):
            b.put(x, 1, z, "woodShapes:cube", 0)
    found = _checks(cfg, b, tmp_path, "caseloop")
    assert "glass-cube-windows" not in found and "window-mixed-glazing" not in found


def test_issue_40_review_round_two(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    # a clear two-wide raised walkway with low cabinets along it, a one-cell aisle: the walkway is floor
    b = _room(Builder, paint, sx=16, sz=6)
    b.fill(1, 1, 1, 14, 1, 2, "concreteShapes:cube", 0, paint(2))
    for x in range(1, 15):
        b.put(x, 1, 3, "cntCabinetBottomRandomLootHelper", 0)
    assert _cramped(cfg, b, tmp_path, "walkway") == 0
    # a spiral stair in the corner of a 29-cell stockroom is not its thirtieth cell of furniture
    b = _room(Builder, paint, sx=8, sz=7)
    b.put(1, 1, 1, "metalStairsSpiralLeft", 0)
    for x in range(2, 7):
        for z in (2, 4):
            b.fill(x, 1, z, x, 2, z, "woodShapes:cube", 0)
    assert _cramped(cfg, b, tmp_path, "spiral") == 0

def _courtyard_lot(Builder, paint, gallery=False):
    """A building on a 40x30 lot: a big room, a loot room reached by a corridor from the west (17 cells indoors,
    two doors) and by a back door off a courtyard that a two-cell passage opens onto from the east lot edge."""
    b = Builder(40, 6, 30)
    b.props = [("PrefabSize", "40, 6, 30"), ("YOffset", "0")]
    b.fill(0, 0, 0, 39, 0, 29, "terrDirt")
    b.fill(2, 1, 2, 37, 4, 27, "concreteShapes:cube", 0, paint(2))     # walls and a roof at y 4

    def carve(x0, z0, x1, z1, inside=True):
        b.clear(x0, 1, z0, x1, 3 if inside else 4, z1)
        if inside:
            b.mark_inside(x0, 1, z0, x1, 3, z1)
    carve(3, 3, 12, 10)                                    # another room
    carve(3, 14, 19, 14)                                   # the corridor
    carve(21, 12, 27, 16)                                  # the loot room
    carve(36, 22, 36, 22)                                  # the passage
    carve(21, 18, 35, 26, inside=False)                    # the courtyard, open to the sky
    for c, rot in (((2, 1, 14), 1), ((11, 1, 14), 1), ((20, 1, 14), 1), ((37, 1, 22), 1), ((22, 1, 17), 0)):
        b.clear(c[0], 1, c[2], c[0], 2, c[2])
        b.put(*c, "commercialDoorV2Grey", rot)
        b.mark_inside(c[0], 1, c[2], c[0], 2, c[2])
    b.put(26, 1, 15, "cntLootChestHeroInsecureT1", 0)
    b.put(25, 1, 16, "cntAmmoPileSmall", 0)
    return b


def test_loot_room_way_in_with_fewest_indoor_steps(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    b = _courtyard_lot(Builder, paint)
    g = _grid(cfg, b, tmp_path, "courtyard")
    loot = design._loot_room(g, {})
    stats, findings = layout.loot_from_outside(g, loot, {}, design._rooms_and_dressing(g)["rooms"])
    assert stats["loot_room_reached_past_rooms"] == 0 and findings      # across the courtyard, three cells indoors


def test_big_loot_room_with_an_outside_door(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    b = Builder(40, 6, 30)
    b.props = [("PrefabSize", "40, 6, 30"), ("YOffset", "0")]
    b.fill(0, 0, 0, 39, 0, 29, "terrDirt")
    b.fill(2, 1, 2, 37, 4, 27, "concreteShapes:cube", 0, paint(2))
    for x0, z0, x1, z1 in ((3, 3, 24, 12), (3, 15, 12, 25)):            # a 22x10 loot room, an office
        b.clear(x0, 1, z0, x1, 3, z1)
        b.mark_inside(x0, 1, z0, x1, 3, z1)
    b.clear(10, 1, 2, 10, 2, 2)
    b.put(10, 1, 2, "commercialDoorV2Grey", 0)             # unlocked, straight onto the lot
    b.mark_inside(10, 1, 2, 10, 2, 2)
    b.put(14, 1, 6, "cntLootChestHeroInsecureT1", 0)
    b.put(15, 1, 6, "cntAmmoPileSmall", 0)
    g = _grid(cfg, b, tmp_path, "bigloot")
    loot = design._loot_room(g, {})
    stats, findings = layout.loot_from_outside(g, loot, {}, design._rooms_and_dressing(g)["rooms"])
    assert findings and stats["loot_room_reached_past_rooms"] == 0


def _gallery_lot(Builder, paint, door):
    """A gallery (x 3..19), a stash room (x 21..30) an arch at x 20 joins to it, and an office, with one door onto
    the lot at `door`."""
    b = Builder(40, 6, 30)
    b.props = [("PrefabSize", "40, 6, 30"), ("YOffset", "0")]
    b.fill(0, 0, 0, 39, 0, 29, "terrDirt")
    b.fill(2, 1, 2, 37, 4, 27, "concreteShapes:cube", 0, paint(2))
    for x0, z0, x1, z1 in ((3, 3, 19, 12), (21, 3, 30, 12), (3, 15, 12, 25), (20, 6, 20, 8)):
        b.clear(x0, 1, z0, x1, 3, z1)
        b.mark_inside(x0, 1, z0, x1, 3, z1)
    b.clear(door, 1, 2, door, 2, 2)
    b.put(door, 1, 2, "commercialDoorV2Grey", 0)
    b.mark_inside(door, 1, 2, door, 2, 2)
    b.put(29, 1, 11, "cntLootChestHeroInsecureT1", 0)
    b.put(28, 1, 11, "cntAmmoPileSmall", 0)
    return b


def test_loot_room_stops_at_an_arch(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    for door, flagged in ((10, False), (25, True)):        # the front door into the gallery; a door into the stash room
        g = _grid(cfg, _gallery_lot(Builder, paint, door), tmp_path, f"gallery{door}")
        loot = design._loot_room(g, {})
        stats, findings = layout.loot_from_outside(g, loot, {}, design._rooms_and_dressing(g)["rooms"])
        assert bool(findings) == flagged, (door, stats)
    # a narrow vault and the floor between block shelving are no arches
    b = _room(Builder, paint, sx=12, sz=12)
    b.fill(4, 1, 1, 4, 3, 7, "concreteShapes:cube", 0, paint(2))
    b.fill(8, 1, 1, 8, 3, 7, "concreteShapes:cube", 0, paint(2))
    for z in (3, 6):
        b.fill(1, 1, z, 3, 1, z, "woodShapes:cube", 0)            # one high: stepped over into the bay between
    b.put(6, 1, 2, "cntLootChestHeroInsecureT1", 0)
    g = _grid(cfg, b, tmp_path, "vault")
    loot = design._loot_room(g, {})
    assert not layout._arches(g, set(loot["_cells"]), 1)
    assert {(x, z) for x, _, z in layout._loot_core(g, loot)[0]} >= {(x, z) for x, y, z in loot["_cells"] if y == 1}

def test_arch_review_round_one(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")

    def check(b, name):
        g = _grid(cfg, b, tmp_path, name)
        return layout.loot_from_outside(g, design._loot_room(g, {}), {}, design._rooms_and_dressing(g)["rooms"])[1]
    # a gap in a line of two-high block shelving across a warehouse loot room is no arch: the door's still a shortcut
    b = Builder(40, 6, 30)
    b.props = [("PrefabSize", "40, 6, 30"), ("YOffset", "0")]
    b.fill(0, 0, 0, 39, 0, 29, "terrDirt")
    b.fill(2, 1, 2, 37, 4, 27, "concreteShapes:cube", 0, paint(2))
    for x0, z0, x1, z1 in ((3, 3, 24, 12), (3, 15, 12, 25)):
        b.clear(x0, 1, z0, x1, 3, z1)
        b.mark_inside(x0, 1, z0, x1, 3, z1)
    for x in [*range(3, 13), *range(16, 25)]:
        b.fill(x, 1, 5, x, 2, 5, "woodShapes:cube", 0)
    b.clear(10, 1, 2, 10, 2, 2)
    b.put(10, 1, 2, "commercialDoorV2Grey", 0)
    b.mark_inside(10, 1, 2, 10, 2, 2)
    b.put(14, 1, 8, "cntLootChestHeroInsecureT1", 0)
    b.put(15, 1, 8, "cntAmmoPileSmall", 0)
    assert check(b, "shelfgap")
    # a transom over the gallery's wall beside the arch doesn't join the gallery to the stash room
    b = _gallery_lot(Builder, paint, 10)
    b.clear(20, 3, 10, 20, 3, 10)
    assert not check(b, "transom")
    # two vestibules off the stash room are two rooms: through one of them from the front door is a short way in
    b = _gallery_lot(Builder, paint, 17)
    b.clear(21, 1, 15, 30, 3, 25)
    b.mark_inside(21, 1, 15, 30, 3, 25)
    b.clear(24, 1, 13, 26, 3, 14)
    b.mark_inside(24, 1, 13, 26, 3, 14)
    assert check(b, "vestibules")


def test_issue_33_fences_and_doors(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    # two five-wide custom gates whose leaves would overlap: refused before anything is built
    b = _ground(Builder)
    with pytest.raises(ValueError):
        ex.fence(b, [(2, 2), (20, 2)], 1, gates=[(8, 2), (12, 2)], openings=[(x, 2) for x in (6, 7, 9, 10, 11, 13, 14)],
                 kit=dict(ex.CHAINLINK, gate="chainlinkGateDoubleWide"))
    assert all(b.is_air(x, 1, 2) for x in range(2, 21))
    # a driveway left at an outside corner of a yard fence is meant
    b = _ground(Builder)
    ex.fence(b, [(2, 2), (12, 2), (12, 12), (2, 12), (2, 2)], 1, openings=[(12, 2)])
    assert "fence-corner" not in _checks(cfg, b, tmp_path, "cornerdrive")
    # a door standing in front of a blank wall
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    b.put(4, 1, 7, "commercialDoorV2Grey", 0)
    assert (4, 1, 7) in [tuple(c) for c in _checks(cfg, b, tmp_path, "blankwall")["door-in-the-open"]["cells"]]
    # an exit sign on a blank wall beside a door in a partition at right angles to it
    b = _room(Builder, paint)
    b.fill(6, 1, 10, 6, 4, 14, "concreteShapes:cube", 0, paint(2))
    b.clear(6, 1, 14, 6, 2, 14)
    b.put(6, 1, 14, "commercialDoorV2Grey", 1)
    b.put(5, 3, 14, f.EXIT_SIGN, fronts_rot(f, f.EXIT_SIGN, "north"))
    assert "exit-sign-off-doorway" in _checks(cfg, b, tmp_path, "partitionexit")
    # a locked yard gate with a way into the yard by a four-cell drop off a ledge
    b = _ground(Builder, 30, 30)
    out = ex.fence(b, [(5, 5), (15, 5), (15, 15), (5, 15), (5, 5)], 1, gates=[(10, 5)])
    b.lock(*out["gates"][0])
    for h, z in ((1, 19), (2, 18), (3, 17), (4, 16)):                  # steps up outside the north fence
        b.fill(9, 1, z, 9, h, z, "concreteShapes:cube", 0, paint(2))
    b.put(9, 4, 15, "concreteShapes:cube", 0, paint(2))                 # a ledge over the fence
    b.put(9, 4, 14, "concreteShapes:cube", 0, paint(2))
    stats, _ = layout.doors_walked_round(_grid(cfg, b, tmp_path, "ledge"))
    assert stats["doors_walked_round"] == 1


def test_issue_33_review_round_one(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    # an exit sign over a door at the prefab's far edge: no crash
    b = _room(Builder, paint, sx=10, sz=10)
    b.clear(8, 1, 9, 8, 2, 9)
    b.put(8, 1, 9, "commercialDoorV2Grey", 0)
    b.put(8, 3, 8, f.EXIT_SIGN, fronts_rot(f, f.EXIT_SIGN, "north"))
    _checks(cfg, b, tmp_path, "edgesign")
    # a door hung beside a doorway raised a block (a riser under the opening) is not standing in the open
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 4, 8, "concreteShapes:cube", 0, paint(2))
    b.clear(4, 2, 8, 4, 3, 8)                              # the opening, over a one-block riser at y 1
    b.put(4, 1, 7, "commercialDoorV2Grey", 0)
    assert "door-in-the-open" not in _checks(cfg, b, tmp_path, "riser")
    # two fence runs meant to join that miss by a cell, end posts diagonal: still a corner that doesn't join
    b = _ground(Builder)
    ex.fence(b, [(2, 2), (10, 2)], 1)
    ex.fence(b, [(11, 3), (20, 3)], 1)
    assert "fence-corner" in _checks(cfg, b, tmp_path, "misaligned")
    # a locked door in a yard wall with steps up beside it and a three-cell drop back down into the yard
    b = _ground(Builder, 30, 30)
    for x0, z0, x1, z1 in ((5, 15, 25, 15), (5, 5, 5, 15), (25, 5, 25, 15), (5, 5, 25, 5)):
        b.fill(x0, 1, z0, x1, 3, z1, "concreteShapes:cube", 0, paint(2))   # the yard's wall, three high
    b.clear(18, 1, 15, 18, 2, 15)
    b.put(18, 1, 15, "commercialDoorV2Grey", 0)
    b.lock(18, 1, 15)
    for h, x in ((1, 19), (2, 20), (3, 21)):                           # steps up outside, beside the door
        b.fill(x, 1, 16, x, h, 16, "concreteShapes:cube", 0, paint(2))
    stats, _ = layout.doors_walked_round(_grid(cfg, b, tmp_path, "lockeddoor"))
    assert stats["doors_walked_round"] == 1


def test_rollup_fake_front_is_not_in_the_open(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    b = _room(Builder, paint)
    b.fill(1, 1, 8, 14, 5, 8, "concreteShapes:cube", 0, paint(2))
    b.put(6, 1, 7, "rollUpDoor3x3Grey", 0)                 # a fake loading-bay front against the solid wall
    assert "door-in-the-open" not in _checks(cfg, b, tmp_path, "fakebay")


def test_diagonal_rollup_gate(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    # a walled yard with its north-east corner cut off by a locked diagonal roll-up gate (vanilla's use of them)
    def yard(gap, rot=0, pocket=False):
        b = _ground(Builder, 20, 20)
        for x in range(2, 16):
            for z in range(2, 16):
                if x in (2, 15) or z in (2, 15):
                    b.fill(x, 1, z, x, 2, z, "concreteShapes:cube", 0, paint(2))
        b.clear(12, 1, 12, 15, 3, 15)
        b.put(14, 1, 14, "rollUpGate4x3DiagonalWhite", rot)
        b.lock(14, 1, 14)
        if gap:
            b.clear(2, 1, 8, 2, 2, 8)                      # a hole in the far wall: the gate gates nothing
        if pocket:
            b.fill(10, 1, 14, 10, 2, 14, "concreteShapes:cube", 0, paint(2))
            b.fill(11, 1, 13, 11, 2, 13, "concreteShapes:cube", 0, paint(2))
        return layout.doors_walked_round(_grid(cfg, b, tmp_path, f"diag{gap}{rot}"))
    stats, findings = yard(False)
    assert stats["doors_walked_round"] == 0 and stats["doors_in_the_open"] == 0
    stats, findings = yard(True)
    assert stats["doors_walked_round"] == 1, stats
    stats, findings = yard(True, pocket=True)              # the first cell beside the panel walled off: from the others
    assert stats["doors_walked_round"] == 1, stats
    stats, findings = yard(False, rot=1)                   # turned the other way, no wall meets either end of its panel
    assert stats["doors_in_the_open"] == 1, stats
    b = _ground(Builder, 20, 20)                           # standing alone, and diagonal door trim, which is no gate
    b.put(10, 1, 10, "rollUpGate4x3DiagonalWhite", 0)
    b.put(3, 1, 3, "corrugatedMetalShapes:doorTrimDiagonal", 0)
    stats, findings = layout.doors_walked_round(_grid(cfg, b, tmp_path, "diagalone"))
    assert stats["doors_in_the_open"] == 1 and stats["doors_walked_round"] == 0, stats



def test_issue_47_loot_room_arches(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")

    def check(b, name):
        g = _grid(cfg, b, tmp_path, name)
        return layout.loot_from_outside(g, design._loot_room(g, {}), {}, design._rooms_and_dressing(g)["rooms"])
    # through the gallery's front door past its arch: the gallery is a room on the way
    stats, findings = check(_gallery_lot(Builder, paint, 10), "front")
    assert not findings and stats["rooms_before_loot_from_outside"] == 1, stats
    # two arches either side of a one-block pier
    b = _gallery_lot(Builder, paint, 10)
    b.fill(20, 1, 7, 20, 3, 7, "concreteShapes:cube", 0, paint(2))
    b.clear(20, 1, 4, 20, 3, 5)
    b.clear(20, 1, 9, 20, 3, 10)
    b.mark_inside(20, 1, 4, 20, 3, 10)
    assert not check(b, "pier")[1]
    # the gallery a step up from the stash room
    b = _gallery_lot(Builder, paint, 10)
    b.fill(3, 1, 3, 19, 1, 12, "concreteShapes:cube", 0, paint(2))
    g = _grid(cfg, b, tmp_path, "step")
    target, beyond = layout._loot_core(g, design._loot_room(g, {}))
    assert not any(x < 20 for x, _, _ in target) and beyond
    # the gallery's way in an open doorway (the room's flood runs out of it); a door far from the stash into its room
    b = _gallery_lot(Builder, paint, 10)
    b.clear(10, 1, 2, 10, 2, 2)
    b.clear(28, 1, 11, 29, 1, 11)
    b.put(30, 1, 12, "cntLootChestHeroInsecureT1", 0)
    b.put(29, 1, 12, "cntAmmoPileSmall", 0)
    b.clear(21, 1, 2, 21, 2, 2)
    b.put(21, 1, 2, "commercialDoorV2Grey", 0)
    b.mark_inside(21, 1, 2, 21, 2, 2)
    assert check(b, "opengallery")[1]
    # inside marks on the floor only: nowhere to stand by the stash indoors, so the cells round the stash again
    b = _gallery_lot(Builder, paint, 10)
    b.clear(10, 1, 2, 10, 2, 2)
    b.inside[:, 2:, :] = False
    stats, findings = check(b, "flooronly")
    assert not findings and stats["rooms_before_loot_from_outside"] == 1, stats     # the air over a marked floor
    # an arcade of three openings between one-block piers
    b = _gallery_lot(Builder, paint, 10)
    b.fill(20, 1, 7, 20, 3, 7, "concreteShapes:cube", 0, paint(2))
    for z0, z1 in ((4, 6), (8, 9), (11, 12)):
        b.clear(20, 1, z0, 20, 3, z1)
        b.mark_inside(20, 1, z0, 20, 3, z1)
    assert not check(b, "arcade")[1]
    # an arch against the one-block front wall, the lot outside it
    b = _gallery_lot(Builder, paint, 10)
    b.fill(20, 1, 6, 20, 3, 8, "concreteShapes:cube", 0, paint(2))
    b.clear(20, 1, 3, 20, 3, 5)
    b.mark_inside(20, 1, 3, 20, 3, 5)
    b.clear(19, 1, 1, 21, 4, 1)                            # the lot right outside the front wall there
    assert not check(b, "frontwall")[1]

def test_issue_47_diagonal_gates(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")

    def gate(name, build):
        b = _ground(Builder, 20, 20)
        b.put(14, 1, 14, "rollUpGate4x3DiagonalWhite", 0)          # its panel from (11, 15) to (15, 11)
        b.lock(14, 1, 14)
        build(b)
        return layout.doors_walked_round(_grid(cfg, b, tmp_path, name))[0]
    # walls behind the panel, and a wall at one end only: round the open end, through the footprint's corner
    def behind(b):
        b.fill(12, 1, 16, 16, 3, 16, "concreteShapes:cube", 0, paint(2))
        b.fill(16, 1, 11, 16, 3, 15, "concreteShapes:cube", 0, paint(2))
        b.fill(15, 1, 11, 15, 3, 11, "concreteShapes:cube", 0, paint(2))
    assert gate("behind", behind)["doors_walked_round"] == 1
    # a fence at the panel's end with its rail on the cell's far edge doesn't meet the panel
    assert gate("farrail", lambda b: ex.fence(b, [(14, 11), (17, 11)], 1))["doors_in_the_open"] == 1
    assert gate("nearrail", lambda b: ex.fence(b, [(11, 14), (11, 17)], 1))["doors_in_the_open"] == 0
    # a yard sealed by walls that meet the panel's ends: no way round from outside its walls
    def sealed(b):
        b.fill(11, 1, 8, 11, 4, 15, "concreteShapes:cube", 0, paint(2))
        b.fill(11, 1, 8, 16, 4, 8, "concreteShapes:cube", 0, paint(2))
        b.fill(16, 1, 8, 16, 4, 11, "concreteShapes:cube", 0, paint(2))
        b.fill(15, 1, 11, 15, 4, 11, "concreteShapes:cube", 0, paint(2))
    assert gate("sealed", sealed)["doors_walked_round"] == 0


def test_issue_50_diagonal_gate_ends(kit, tmp_path):
    cfg, Builder, paint, f, ex = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    # a pedestrian gate in the panel's south-east end cell: its leaf on the edge the panel reaches, or the far one
    for rot, open_ in ((2, 0), (0, 1)):
        b = _ground(Builder, 20, 20)
        b.put(14, 1, 14, "rollUpGate4x3DiagonalWhite", 0)          # its panel from (11, 15) to (15, 11)
        b.lock(14, 1, 14)
        b.put(15, 1, 11, "chainlinkFenceDoor", rot)
        found = {x["check"]: x["cells"] for x in layout.doors_walked_round(_grid(cfg, b, tmp_path, f"leaf{rot}"))[1]}
        assert ((12, 1, 14) in found.get("door-in-the-open", [])) == bool(open_), (rot, found)   # the roll-up gate



def test_issue_53_floor_marks_and_plate_roofs(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")
    # a prefab that marks only its floor blocks finds the same rooms as one that marks the air
    b = _gallery_lot(Builder, paint, 10)
    air = len(design._rooms_and_dressing(_grid(cfg, b, tmp_path, "airmarks"))["rooms"])
    marked = b.inside[:, 1, :].copy()
    b.inside[:] = False
    b.inside[:, 0, :] = marked
    assert len(design._rooms_and_dressing(_grid(cfg, b, tmp_path, "floormarks"))["rooms"]) == air > 0
    # a low stash room behind a locked door, steps from the lot up onto the plate roof over it
    b = Builder(20, 8, 20)
    b.props = [("PrefabSize", "20, 8, 20"), ("YOffset", "0")]
    b.fill(0, 0, 0, 19, 0, 19, "terrDirt")
    b.fill(4, 1, 4, 12, 2, 12, "concreteShapes:cube", 0, paint(2))
    b.clear(5, 1, 5, 11, 2, 11)
    b.mark_inside(5, 1, 5, 11, 2, 11)
    b.fill(4, 3, 4, 12, 3, 12, "woodShapes:plate", 0)              # the roof: plates to walk on
    b.clear(8, 1, 4, 8, 2, 4)
    b.put(8, 1, 4, "commercialDoorV2Grey", 0)
    b.lock(8, 1, 4)
    b.mark_inside(8, 1, 4, 8, 2, 4)
    b.put(14, 1, 8, "concreteShapes:cube", 0, paint(2))           # steps up to it
    b.fill(13, 1, 8, 13, 2, 8, "concreteShapes:cube", 0, paint(2))
    b.put(10, 1, 10, "cntLootChestHeroInsecureT1", 0)
    b.put(9, 1, 10, "cntAmmoPileSmall", 0)
    b.fill(13, 1, 13, 19, 3, 19, "concreteShapes:cube", 0, paint(2))   # an office across the lot, so there is
    b.clear(14, 1, 14, 18, 2, 18)                                       # another room to go past
    b.mark_inside(14, 1, 14, 18, 2, 18)
    g = _grid(cfg, b, tmp_path, "plateroof")
    stats, findings = layout.loot_from_outside(g, design._loot_room(g, {}), {}, design._rooms_and_dressing(g)["rooms"])
    assert not findings, stats
    # floor-only marks under plates laid over the slab: still the room; a long counter on the slab is not a second
    for name, top in (("plates", "woodShapes:plate"), ("counter", "concreteShapes:cube")):
        b = _room(Builder, paint, sx=20, sz=10)
        b.inside[:] = False
        b.inside[1:9, 0, 1:19] = True
        if top == "woodShapes:plate":
            b.fill(1, 1, 1, 18, 1, 8, top, 0)
        else:
            b.fill(2, 1, 4, 17, 1, 4, top, 0, paint(2))
        assert len(design._rooms_and_dressing(_grid(cfg, b, tmp_path, name))["rooms"]) == 1, name
    # plates standing upright along a wall, cladding it, are no floor
    import shapes
    up = next(r for r in range(24) if (lambda b_: b_[1][1] - b_[0][1])(shapes.box("woodShapes:plate", r)) > 0.9)
    b = _room(Builder, paint, sx=20, sz=10)
    b.inside[:] = False
    b.inside[1:9, 0, 1:19] = True
    b.fill(1, 1, 1, 18, 1, 1, "woodShapes:plate", up)
    assert len(design._rooms_and_dressing(_grid(cfg, b, tmp_path, "cladding"))["rooms"]) == 1


def test_counters_umbrellas_steps_and_weak_gates(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")

    # hollow counter left open vs covered by sink/gasRange, plus missing corner cabinet & umbrella without table
    b = _room(Builder, paint, sx=16, sz=16)
    b.put(3, 1, 1, "cntCounterHollowCabinet", 0)            # uncovered hole on top
    b.put(4, 1, 1, "cntCounterHollowCabinet", 0)            # covered by sinkKitchen -> ok
    f.back_to(b, 4, 2, 1, "sinkKitchen", "south")
    b.put(5, 1, 1, "cntCounterHollowCabinet", 0)            # covered by cntgasRangeGrey -> ok
    f.back_to(b, 5, 2, 1, "cntgasRangeGrey", "south")
    # inside corner (1, 1, 1) left empty between two perpendicular cabinet runs against south (z=0) and west (x=0)
    b.put(2, 1, 1, "cntCabinetBottomFiller", 0)
    b.put(1, 1, 2, "cntCabinetBottomFiller", 1)
    b.put(8, 1, 8, "umbrellaTableUpWhite", 0)               # bare floor cube, no table
    g = _grid(cfg, b, tmp_path, "counters_bad")
    found = {x["check"]: x for x in layout.counters_and_umbrellas(g)[1]}
    assert [tuple(c) for c in found["hollow-counter-open"]["cells"]] == [(3, 1, 1)]
    assert [tuple(c) for c in found["missing-corner-cabinet"]["cells"]] == [(1, 1, 1)]
    assert [tuple(c) for c in found["umbrella-without-table"]["cells"]] == [(8, 1, 8)]

    # fix all three
    b.put(3, 1, 1, "cntCabinetBottomFiller", 0)
    b.put(1, 1, 1, "cntCabinetBottomFiller", 0)
    b.put(8, 1, 8, "decoTableRound", 0)
    b.put(8, 2, 8, "umbrellaTableUpWhite", 0)
    assert not layout.counters_and_umbrellas(_grid(cfg, b, tmp_path, "counters_good"))[1]
    with pytest.raises(ValueError, match="table"):
        f.face(b, 10, 1, 10, "umbrellaTableUpWhite", "north")

    # exterior door raised 1 block above outside ground without steps
    b = Builder(16, 8, 16)
    b.props = [("PrefabSize", "16, 8, 16"), ("YOffset", "0")]
    b.fill(0, 0, 0, 15, 0, 15, "terrDirt")
    b.fill(4, 1, 4, 12, 1, 12, "concreteShapes:cube", 0, paint(2))   # raised foundation at y=1, indoor floor y=2
    for x in range(4, 13):
        for z in (4, 12):
            b.fill(x, 2, z, x, 5, z, "concreteShapes:cube", 0, paint(2))
    for z in range(4, 13):
        for x in (4, 12):
            b.fill(x, 2, z, x, 5, z, "concreteShapes:cube", 0, paint(2))
    b.mark_inside(5, 2, 5, 11, 5, 11)
    b.clear(8, 2, 4, 8, 3, 4)
    b.put(8, 2, 4, "commercialDoorV2Grey", 0)
    found = {x["check"]: x for x in layout.exterior_steps(_grid(cfg, b, tmp_path, "nosteps"))[1]}
    assert [tuple(c) for c in found["exterior-door-no-steps"]["cells"]] == [(8, 2, 4)]
    b.put(8, 1, 3, "concreteShapes:cube", 0, paint(2))      # add step outside
    assert not layout.exterior_steps(_grid(cfg, b, tmp_path, "withsteps"))[1]

    # weak key-rack-gated door (<= 100 HP) vs sturdy iron door
    b = _room(Builder, paint, sx=14, sz=14)
    b.fill(1, 1, 7, 12, 4, 7, "concreteShapes:cube", 0, paint(2))
    b.clear(6, 1, 7, 6, 2, 7)
    b.put(6, 1, 7, "commercialGlassDoor", 0)
    f.gated_door(b, door=(6, 1, 7), source=(3, 2, 1), back="south", index=1)
    g = _grid(cfg, b, tmp_path, "weakgate")
    _, _, gates = design._gates(g, design._trigger_records(g))
    found = {x["check"]: x for x in layout.weak_gated_doors(g, gates)[1]}
    assert "weak-gated-door" in found
    b.put(6, 1, 7, "ironDoorGrey", 0)
    b.lock(6, 1, 7)
    g = _grid(cfg, b, tmp_path, "stronggate")
    _, _, gates = design._gates(g, design._trigger_records(g))
    assert not layout.weak_gated_doors(g, gates)[1]


def test_lights_workstations_floating_and_device_facing(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    design = importlib.import_module("sdtdkit.poi.design")

    b = _room(Builder, paint, sx=16, sz=16)
    # unlit lamp
    b.put(8, 4, 8, "ceilingLight02", 0)
    # live heat-generating collector
    b.put(3, 1, 3, "cntApiary", 0)
    # floating standing lantern & floating control panel top (over air)
    b.put(5, 3, 5, "lanternDecorLightRandomHelper", 0)
    b.put(6, 3, 6, "controlPanelTop01", 0)
    # hanging lantern over air is fine
    b.put(10, 3, 10, "lanternOld_04", 0)
    # countertop appliances & horn speaker on the floor
    b.put(3, 1, 10, "cntSodaFountain", 0)
    b.put(5, 1, 10, "cntCoffeeMaker", 0)
    b.put(7, 1, 10, "cntChemPileSmall", 0)
    b.put(9, 1, 10, "loudspeaker", 0)
    # desk with open side jammed into south wall (rot 2 -> open side south = z-1 = wall at z=0)
    b.put(12, 1, 1, "cntDeskMetalGreyRandomLootHelper", 2)
    # desk facing north (rot 0 -> open side north) with laptop facing south (wrong way)
    b.put(12, 1, 8, "cntDeskMetalGreyRandomLootHelper", 0)
    b.put(12, 2, 8, "decoLaptop", 2)
    # counter beside a single chair (north) with radioHam facing south (rot 2 -> south, away from chair at north!)
    b.put(12, 1, 12, "cntCabinetBottomFiller", 0)
    b.put(12, 1, 13, "chairWood01", 2)
    b.put(12, 2, 12, "radioHam", 2)                         # rot 2 faces south, away from chair at north!
    # microwave turned 90 deg sideways against west wall (rot 0 faces east -> back west? wait: rot 2 faces west,
    # rot 1 faces south -> sideways against west wall!)
    b.put(1, 1, 7, "cntCabinetBottomFiller", 0)
    b.put(1, 2, 7, "cntMicrowaveRandomLootHelper", 1)       # faces south, wall is on west -> sideways!

    g = _grid(cfg, b, tmp_path, "issues_bad")
    view = design._WalkView(g)
    found = {}
    for fn in (design._furniture, lambda g_: design._facing(g_, view), design._lights, design._workstations):
        for item in fn(g)[1]:
            found[item["check"]] = item
    for chk in ("lights-unlit", "live-workstation", "prop-floating", "prop-on-floor",
                "desk-facing-wall", "device-facing-away", "prop-facing-wall"):
        assert chk in found, f"missing {chk}: {sorted(found)}"
    assert (5, 3, 5) in [tuple(c) for c in found["prop-floating"]["cells"]]
    assert (6, 3, 6) in [tuple(c) for c in found["prop-floating"]["cells"]]
    assert (10, 3, 10) not in [tuple(c) for c in found["prop-floating"]["cells"]]
    assert set(found["prop-on-floor"]["blocks"]) >= {"cntSodaFountain", "cntCoffeeMaker", "cntChemPileSmall", "loudspeaker"}
    assert "cntMicrowaveRandomLootHelper" in found["prop-facing-wall"]["blocks"]
    assert set(found["device-facing-away"]["blocks"]) >= {"decoLaptop", "radioHam"}

    # verify helpers fix or refuse each mistake
    with pytest.raises(ValueError, match="float"):
        f.face(b, 5, 3, 12, "controlPanelTop01", "north")
    with pytest.raises(ValueError, match="floor"):
        f.face(b, 4, 1, 12, "cntSodaFountain", "north")

    b = _room(Builder, paint, sx=16, sz=16)
    b.put(8, 4, 8, "ceilingLight02", 0)
    b.light_on(8, 4, 8)
    b.put(3, 1, 3, "cntChemistryStationBustedRandomLootHelper", 0)
    b.put(10, 3, 10, "lanternOld_04", 0)
    b.put(1, 1, 7, "cntCabinetBottomFiller", 0)
    f.back_to(b, 1, 2, 7, "cntMicrowaveRandomLootHelper", "west")
    b.put(12, 1, 8, "cntDeskMetalGreyRandomLootHelper", 0)
    f.face(b, 12, 2, 8, "decoLaptop", "north")
    b.put(12, 1, 12, "cntCabinetBottomFiller", 0)
    f.face(b, 12, 1, 13, "chairWood01", "south")
    f.face(b, 12, 2, 12, "radioHam", "north")
    g = _grid(cfg, b, tmp_path, "issues_good")
    view = design._WalkView(g)
    found = {}
    for fn in (design._furniture, lambda g_: design._facing(g_, view), design._lights, design._workstations):
        for item in fn(g)[1]:
            found[item["check"]] = item
    for chk in ("lights-unlit", "live-workstation", "prop-floating", "prop-on-floor",
                "desk-facing-wall", "device-facing-away", "prop-facing-wall"):
        assert chk not in found, f"unexpected {chk}: {found[chk]}"


def test_trader_stations_are_lootable(kit, tmp_path):
    """A trader's stations are the busted ones players can search, as in all 5 vanilla traders."""
    cfg, Builder, paint, _, _ = kit
    design = importlib.import_module("sdtdkit.poi.design")

    def found(name, blocks, trader="True"):
        b = _room(Builder, paint)
        if trader:
            b.props.append(("TraderArea", trader))
        for i, block in enumerate(blocks):
            b.put(3 + 3 * (i % 4), 1, 4 + 4 * (i // 4), block, 0)
        g = _grid(cfg, b, tmp_path, name)
        stats, findings = design._workstations(g)
        return g, stats, {f["check"]: f for f in findings}

    live = ["workbench", "forge", "cementMixer", "chemistryStation", "cntDewCollector", "campfire"]
    g, stats, bad = found("trader_live", live)
    assert set(bad) == {"trader-working-station"}              # not live-workstation as well
    item = bad["trader-working-station"]
    assert item["severity"] == "error" and stats["live_workstations"] == len(live)
    assert set(item["blocks"]) == set(live) and len(item["cells"]) == len(live)
    assert "workbench -> cntWorkbenchBustedRandomLootHelper" in item["message"]
    assert "No lootable version is known for campfire" in item["message"]

    # what it says to use instead takes the same room, can be searched and passes
    good = list(design.LOOTABLE_STATIONS.values())
    for station, swap in {**design.LOOTABLE_STATIONS, **design.EMPTY_STATIONS}.items():
        assert g.gd.multidim(station) == g.gd.multidim(swap), station
        assert g.gd.blocks[swap].findall(".//property[@name='LootList']"), swap
    assert not found("trader_good", good + ["tableSaw"])[2]

    # a wreck with nothing in it, only where players expect to search it
    assert set(found("trader_empty", ["cntCollapsedWorkbenchEmpty"])[2]) == {"trader-empty-station"}
    assert not found("house_empty", ["cntCollapsedWorkbenchEmpty"], trader=None)[2]

    # other POIs keep the general check, and TraderArea reads as the game's bool does
    assert set(found("house_live", ["workbench"], trader=None)[2]) == {"live-workstation"}
    assert set(found("not_trader", ["workbench"], trader="False")[2]) == {"live-workstation"}
    assert set(found("trader_lower", ["workbench"], trader="true")[2]) == {"trader-working-station"}


def test_trader_station_without_heat(kit, tmp_path, monkeypatch):
    """A mod's working station that makes no heat still can't be looted."""
    cfg, Builder, paint, _, _ = kit
    design = importlib.import_module("sdtdkit.poi.design")
    for trader, expected in ((True, {"trader-working-station"}), (False, set())):
        b = _room(Builder, paint)
        b.props.append(("TraderArea", str(trader)))
        b.put(4, 1, 4, "workbench", 0)
        g = _grid(cfg, b, tmp_path, f"no_heat_{trader}")
        real = g.gd.props
        with monkeypatch.context() as m:
            m.setattr(g.gd, "props", lambda n: {k: v for k, v in real(n).items() if k != "HeatMapStrength"})
            assert {f["check"] for f in design._workstations(g)[1]} == expected


@pytest.mark.parametrize("block, cls", [("workbench", "BlockWorkstation"), ("workbench", "Workstation, Assembly-CSharp"),
                                        ("cntCollapsedWorkbench", "Workstation")])
def test_trader_station_by_its_class(kit, tmp_path, monkeypatch, block, cls):
    """A mod's working station is found by the class the game gives it, however it is spelled or the block named."""
    cfg, Builder, paint, _, _ = kit
    design = importlib.import_module("sdtdkit.poi.design")
    b = _room(Builder, paint)
    b.props.append(("TraderArea", "True"))
    b.put(4, 1, 4, block, 0)
    g = _grid(cfg, b, tmp_path, "by_class")
    real = g.gd.props
    monkeypatch.setattr(g.gd, "props", lambda n: {**real(n), "Class": cls} if n == block else real(n))
    assert [f["check"] for f in design._workstations(g)[1]] == ["trader-working-station"]


def test_vanilla_wrecks_are_not_stations(kit):
    design = importlib.import_module("sdtdkit.poi.design")
    gd = design._gamedata(kit[0])
    wrecks = [n for n in gd.blocks if n.startswith("cntCollapsed")] + ["tableSaw", "cntForgeWorkstationBroken"]
    assert len(wrecks) > 5 and not [n for n in wrecks if design._is_station(gd.props(n))]
    assert all(design._is_station(gd.props(n)) for n in (*design.LOOTABLE_STATIONS, "campfire", "cntApiary"))


@pytest.mark.parametrize("name", ["trader_bob", "trader_hugh", "trader_jen", "trader_joel", "trader_rekt"])
def test_vanilla_traders_have_no_working_stations(kit, name):
    design = importlib.import_module("sdtdkit.poi.design")
    g = design._Grid(kit[0], design.find(kit[0], name))
    assert design._workstations(g) == ({"live_workstations": 0}, [])
    assert set(g.nim.values()) >= {v for v in design.LOOTABLE_STATIONS.values() if "Busted" in v}


def test_pr66_review_round_one_regressions(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    layout = importlib.import_module("sdtdkit.poi.layout")
    design = importlib.import_module("sdtdkit.poi.design")

    # 1. wall-mounted fixtures (medicine cabinet, wallMountSink) against a wall over air are accepted by furnish
    b = _room(Builder, paint, sx=16, sz=16)
    f.back_to(b, 4, 2, 1, "cntMedicineCabinetClosedRandomLootHelper", "south")
    f.back_to(b, 6, 2, 1, "wallMountSinkCommercial", "south")
    # 2. multi-block ground vehicles (semiFlatbed*) are accepted on flat concrete
    b_lot = Builder(20, 6, 20)
    b_lot.fill(0, 0, 0, 19, 0, 19, "concreteShapes:cube", 0, paint(2))
    f.face(b_lot, 6, 1, 6, "semiFlatbedFront", "west")
    f.face(b_lot, 6, 1, 14, "semiFlatbedBack", "west")

    # 3. upright diagonal rotations (24-27) still trigger prop-floating and prop-on-floor
    b = _room(Builder, paint, sx=16, sz=16)
    b.put(5, 3, 5, "lanternOld_01", 24)
    b.put(8, 1, 8, "decoLaptop", 24)
    g = _grid(cfg, b, tmp_path, "diag")
    found = {x["check"]: x for x in design._facing(g, design._WalkView(g))[1]}
    assert "prop-floating" in found and (5, 3, 5) in [tuple(c) for c in found["prop-floating"]["cells"]]
    assert "prop-on-floor" in found and (8, 1, 8) in [tuple(c) for c in found["prop-on-floor"]["cells"]]

    # 4. double door step detection is symmetric across rot 0 and rot 2 (step on one half only warns on both)
    for rot, px in ((0, 8), (2, 7)):
        bd = Builder(16, 8, 16)
        bd.props = [("PrefabSize", "16, 8, 16"), ("YOffset", "0")]
        bd.fill(0, 0, 0, 15, 0, 15, "terrDirt")
        bd.fill(4, 1, 4, 12, 1, 12, "concreteShapes:cube", 0, paint(2))
        for x in range(4, 13):
            for z in (4, 12):
                bd.fill(x, 2, z, x, 5, z, "concreteShapes:cube", 0, paint(2))
        for z in range(4, 13):
            for x in (4, 12):
                bd.fill(x, 2, z, x, 5, z, "concreteShapes:cube", 0, paint(2))
        bd.mark_inside(5, 2, 5, 11, 5, 11)
        bd.clear(7, 2, 4, 8, 3, 4)
        bd.put(px, 2, 4, "commercialGlassDoorDouble", rot)
        bd.put(7, 1, 3, "concreteShapes:cube", 0, paint(2))       # step on left half only
        _, fs = layout.exterior_steps(_grid(cfg, bd, tmp_path, f"dbl_half_{rot}"))
        assert len(fs) == 1 and len(fs[0]["cells"]) == 1, (rot, fs)
        bd.put(8, 1, 3, "concreteShapes:cube", 0, paint(2))       # step on both halves -> clean
        assert not layout.exterior_steps(_grid(cfg, bd, tmp_path, f"dbl_full_{rot}"))[1]

    # 5. desk colour does not hide device-facing-away; 6. all 5 microwave variants caught sideways
    b = _room(Builder, paint, sx=16, sz=16)
    b.put(12, 1, 8, "cntDeskMetalBrownRandomLootHelper", 0)       # brown desk (basis=corner in fronts.json)
    b.put(12, 2, 8, "decoLaptop", 2)                              # faces south, desk open north
    mws = ("cntMicrowaveOvenVer1Closed", "cntMicrowaveOvenVer1Open",
           "cntMicrowaveOvenVer2Closed", "cntMicrowaveOvenVer2Open", "cntMicrowaveRandomLootHelper")
    for i, mw in enumerate(mws):
        b.put(1, 1, 3 + 2 * i, "cntCabinetBottomFiller", 0)
        b.put(1, 2, 3 + 2 * i, mw, 1)                             # faces south, west wall at x=0 -> sideways
    g = _grid(cfg, b, tmp_path, "desks_mws")
    found = {x["check"]: x for x in design._facing(g, design._WalkView(g))[1]}
    assert "device-facing-away" in found and "decoLaptop" in found["device-facing-away"]["blocks"]
    assert "prop-facing-wall" in found and set(mws) <= set(found["prop-facing-wall"]["blocks"])

    # 7. Builder.light_on resolves child cells of multi-block lights and rejects negative coordinates
    b = _room(Builder, paint, sx=16, sz=16)
    b.put(6, 4, 6, "fluorescentLight", 0)
    child = b.children_of[(6, 4, 6)][0]
    b.light_on(*child)
    assert not design._lights(_grid(cfg, b, tmp_path, "fl_child"))[1]
    with pytest.raises(AssertionError):
        b.light_on(-1, 4, 6)

    # 9. door omitting MaxDamage resolves material HP (elevatorTest -> Mwood_regular 225 HP, not 0 HP)
    b = _room(Builder, paint, sx=14, sz=14)
    b.fill(1, 1, 7, 12, 4, 7, "concreteShapes:cube", 0, paint(2))
    b.clear(5, 1, 7, 6, 2, 7)
    b.put(6, 1, 7, "elevatorTest", 0)
    b.put(3, 2, 1, "keyRackWood01", 0)
    b.trigger(3, 2, 1, fires=(1,), unlock=True)
    b.trigger(6, 1, 7, fired_by=(1,))
    g = _grid(cfg, b, tmp_path, "mat_hp")
    _, _, gates = design._gates(g, design._trigger_records(g))
    assert not layout.weak_gated_doors(g, gates)[1]


def test_pr66_review_round_two_regressions(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    design = importlib.import_module("sdtdkit.poi.design")

    # 1. floating controlPanelTop* caught uniformly across all colours, while wall-mounted is allowed
    b = _room(Builder, paint, sx=16, sz=16)
    panels = ("controlPanelTop03Grey", "controlPanelTop03White", "controlPanelTop03",
              "controlPanelTop04", "controlPanelTop05", "controlPanelTop06")
    for i, nm in enumerate(panels):
        with pytest.raises(ValueError, match="float"):
            f.face(b, 3 + 2 * i, 3, 8, nm, "north")
        b.put(3 + 2 * i, 3, 8, nm, 0)                         # floating in mid-air
    # wall-mounted over air (against south wall z=0) is allowed in both furnish and poi design
    f.back_to(b, 4, 3, 1, "controlPanelTop03Grey", "south")
    f.back_to(b, 6, 3, 1, "controlPanelTop03White", "south")
    g = _grid(cfg, b, tmp_path, "cp_float")
    found = {x["check"]: x for x in design._facing(g, design._WalkView(g))[1]}
    assert "prop-floating" in found
    assert set(panels) <= set(found["prop-floating"]["blocks"])
    assert (4, 3, 1) not in [tuple(c) for c in found["prop-floating"]["cells"]]
    assert (6, 3, 1) not in [tuple(c) for c in found["prop-floating"]["cells"]]

    # 2. rare countertop appliance variants caught on the floor in both furnish and poi design
    b = _room(Builder, paint, sx=16, sz=16)
    rare = ("cntMicrowaveOvenVer1Open", "cntMicrowaveOvenVer1Closed", "cntMicrowaveOvenVer2Open",
            "cntCashRegister", "decoLaptopScreen2")
    for i, nm in enumerate(rare):
        with pytest.raises(ValueError, match="floor"):
            f.face(b, 3 + 2 * i, 1, 8, nm, "north")
        b.put(3 + 2 * i, 1, 8, nm, 0)
    g = _grid(cfg, b, tmp_path, "rare_floor")
    found = {x["check"]: x for x in design._facing(g, design._WalkView(g))[1]}
    assert "prop-on-floor" in found and set(rare) <= set(found["prop-on-floor"]["blocks"])

    # 3. Builder.light_on refuses non-Light blocks (such as a powered door's child cell) without changing meta
    b = _room(Builder, paint, sx=16, sz=16)
    b.clear(6, 1, 0, 6, 2, 0)
    b.put(6, 1, 0, "vaultDoor01_Powered", 0)
    before = int(b.blocks[0, 1, 6])
    with pytest.raises(ValueError, match="Light"):
        b.light_on(6, 2, 0)
    assert int(b.blocks[0, 1, 6]) == before

    # 4. cntDeskSafe* is not treated as a desk for desk-facing-wall or device-facing-away
    b = _room(Builder, paint, sx=16, sz=16)
    b.put(6, 1, 1, "cntDeskSafe", 2)                          # safe pushed against south wall
    b.put(6, 2, 1, "decoLaptop", 0)                           # facing north (away from safe's rot 2)
    g = _grid(cfg, b, tmp_path, "desksafe")
    assert not design._furniture(g)[1]
    found = {x["check"]: x for x in design._facing(g, design._WalkView(g))[1]}
    assert "device-facing-away" not in found

    # 5. umbrellaTable* refused at y=0 as well as y>0
    b = Builder(8, 6, 8)
    with pytest.raises(ValueError, match="table"):
        f.face(b, 4, 0, 4, "umbrellaTableUpWhite", "north")


def test_pr66_review_round_three_regressions(kit, tmp_path):
    cfg, Builder, paint, f, _ = kit
    design = importlib.import_module("sdtdkit.poi.design")

    # 1. corrugatedMetalShapes:cube floor is still treated as a floor (not misread via 'gate' in 'corrugated')
    b = _room(Builder, paint, sx=16, sz=16)
    b.fill(0, 0, 0, 15, 0, 15, "corrugatedMetalShapes:cube", 0, paint(2))
    for nm in ("sinkKitchen", "cntCoffeeMaker", "decoLaptop", "cntMedicineCabinetClosedRandomLootHelper"):
        with pytest.raises(ValueError, match="floor"):
            f.face(b, 6, 1, 6, nm, "north")
    b.put(4, 1, 6, "sinkKitchen", 0)
    b.put(6, 1, 6, "cntCoffeeMaker", 0)
    b.put(8, 1, 6, "decoLaptop", 0)
    b.put(10, 1, 6, "cntMedicineCabinetClosedRandomLootHelper", 0)
    g = _grid(cfg, b, tmp_path, "corrugated_floor")
    found = {x["check"]: x for x in design._facing(g, design._WalkView(g))[1]}
    assert "prop-on-floor" in found and {"sinkKitchen", "cntCoffeeMaker", "decoLaptop"} <= set(found["prop-on-floor"]["blocks"])
    assert "medicine-on-floor" in found

    # 2. controlPanelTop* floating beside catwalkV2RailOnly is rejected by both furnish and poi design
    b = _room(Builder, paint, sx=16, sz=16)
    b.put(6, 3, 6, "corrugatedMetalShapes:catwalkV2RailOnly", 0)
    with pytest.raises(ValueError, match="float"):
        f.face(b, 6, 3, 7, "controlPanelTop03Grey", "north")
    b.put(6, 3, 7, "controlPanelTop03Grey", 0)
    g = _grid(cfg, b, tmp_path, "cp_rail")
    found = {x["check"]: x for x in design._facing(g, design._WalkView(g))[1]}
    assert "prop-floating" in found and (6, 3, 7) in [tuple(c) for c in found["prop-floating"]["cells"]]

    # 3. pictureDeskFrame* and cntBookPile01 floating over air are flagged by poi design;
    # 4. rare countertop variants (decoLaptopScreen2, cntMicrowaveOvenVer1Open, cntCashRegister) also need support
    b = _room(Builder, paint, sx=16, sz=16)
    floaters = ("pictureDeskFrameRandomHelper", "cntBookPile01",
                "decoLaptopScreen2", "cntMicrowaveOvenVer1Open", "cntCashRegister")
    for i, nm in enumerate(floaters):
        b.put(3 + 2 * i, 3, 8, nm, 0)
    for nm in ("decoLaptopScreen2", "cntMicrowaveOvenVer1Open", "cntCashRegister"):
        with pytest.raises(ValueError, match="float"):
            f.face(b, 4, 3, 12, nm, "north")
    g = _grid(cfg, b, tmp_path, "float_rare")
    found = {x["check"]: x for x in design._facing(g, design._WalkView(g))[1]}
    assert "prop-floating" in found and set(floaters) <= set(found["prop-floating"]["blocks"])
