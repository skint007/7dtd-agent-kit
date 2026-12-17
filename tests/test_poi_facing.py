"""Prop fronts (scripts/fronts.json) and the facing design check. The lookups need only the shipped table; the
design check builds a room, so it needs a game install like test_poi_design."""

import sys
from pathlib import Path

import pytest

from sdtdkit.poi import scripts

sys.path.insert(0, str(Path(scripts.__file__).parent))
import fronts  # noqa: E402


@pytest.mark.parametrize("name,front", [
    ("cntToilet03", "south"),               # TowardsPlacer: tank north at rotation 0
    ("oldChair1Brown", "south"),            # faces its table on the south
    ("chairWood01", "north"),
    ("officeChair01Black", "north"),
    ("officeChair01", "north"),             # too few clean placements of its own: pooled with its model's
    ("parkBenchA", "north"),
    ("fastFoodBoothBenchBrown", "east"),    # sideways, no Place property
    ("wallClock", "south"),
    ("pictureSmallRandomHelper", "north"),
    ("sinkKitchen", "north"),
    ("keyRackWood01", "north"),
    ("cntMicrowaveRandomLootHelper", "east"),   # TowardsPlacer90: faces east at rotation 0
    ("radioHam", "north"),                      # vanilla wall evidence overrules Place=TowardsPlacer
])
def test_known_fronts(name, front):
    assert fronts.front(name) == front


def test_off_floor_and_needs_support():
    for name in ("sinkKitchen", "counterMountedSinkCommercial", "cntgasRangeBlack", "cntgasRangeGrey",
                 "cntSodaFountain", "cntCoffeeMaker", "cntMicrowaveRandomLootHelper",
                 "cntMicrowaveOvenVer1Closed", "cntMicrowaveOvenVer1Open", "cntMicrowaveOvenVer2Open",
                 "cntChemPileSmall", "cntCashRegister", "cntCashRegisterRandomLootHelper",
                 "decoLaptop", "decoLaptopScreen2", "radioHam", "loudspeaker", "speaker",
                 "controlPanelTop01", "controlPanelTop03White", "umbrellaTableUpWhite"):
        assert fronts.off_floor(name), f"{name} should be off_floor"
    for name in ("pedestalSink", "utilitySink", "cntToilet03", "cntFridgeStainlessSteel",
                 "controlPanelBase01", "lanternOld_01", "lanternDecorLightRandomHelper"):
        assert fronts.off_floor(name) is None, f"{name} is a floor/surface prop, not off_floor"
    for name in ("lanternDecorLightRandomHelper", "lanternOld_01", "decoLaptop", "cntCoffeeMaker"):
        assert fronts.needs_support(name), f"{name} should need support below"
    for name in ("lanternOld_02", "lanternOld_03", "lanternOld_04", "loudspeaker",
                 "cntMedicineCabinetClosedRandomLootHelper", "wallMountSinkCommercial"):
        assert not fronts.needs_support(name), f"{name} mounts on walls/ceilings, not resting below"
    for name in ("semiFlatbedFront", "semiFlatbedMiddle", "semiFlatbedBack"):
        assert fronts.off_floor(name) is None, f"{name} is a ground vehicle, not off_floor"


def test_needs_support_refreshes_on_data_reload(monkeypatch):
    assert fronts.needs_support("decoLaptop")
    monkeypatch.setattr(fronts, "_DATA", {"blocks": {}, "off_floor": {}})   # legacy table without needs_support
    assert not fronts.needs_support("decoLaptop")


def test_off_floor_tie_breaker_is_order_independent():
    from collections import Counter
    from sdtdkit.poi import facing
    a = Counter({"0:model": 20, "1:solid": 20, "0:floor": 3, "2:solid": 12})
    b = Counter({"1:solid": 20, "0:model": 20, "2:solid": 12, "0:floor": 3})
    assert facing.off_floor(a) == facing.off_floor(b)
    assert facing.off_floor(Counter({"0:model": 20, "1:solid": 20, "0:floor": 1, "2:solid": 12})) == \
        facing.off_floor(Counter({"1:solid": 20, "0:model": 20, "2:solid": 12, "0:floor": 1}))


@pytest.mark.parametrize("name,front", [
    ("cntSedan01Red", "north"),             # the wall rule said west: parked cars have a kerb at their side
    ("cntMinivan01Orange", "north"),
    ("cntPickupTruck01Grey", "north"),
    ("cntCar03SedanDamage0v01", "north"),
    ("cntPoliceCar01", "north"),            # blocks.xml TowardsPlacer said south
    ("cntBusSchool", "north"),
    ("cntSedan01Black", "north"),
    ("backhoeWhite", "west"),               # the loader bucket
    ("cntSemiTruck01ModularFrontBlue", "north"),        # Entities/Industrial, not Vehicles
    ("cntSemiTruck01ModularRearEndOnly", "north"),      # was Place south
    ("cntSemiTruck01ModularRearEndFlatbedStraight", "north"),
    ("semiFlatbedBack", "west"),            # trailer pieces lie rot 1 behind a rot 0 cab in part_semi_truck
    ("semiFlatbedFrontTraderOnly", "west"),
    ("4x4Static", "north"),                 # trader display vehicles
    ("gyrocopterStatic", "north"),
    ("motorcycleStatic", "north"),
    ("decoWildWestWagon", "east"),
    ("excavatorWhite", "west"),             # the boom; the counterweight is at the back
    ("excavatorClawWhite", "west"),
])
def test_vehicle_fronts_from_renders(name, front):
    assert fronts.front(name) == front
    assert fronts.info(name)["basis"] == "render"


def test_vehicles_without_a_clear_front_refuse():
    for name in ("crushedCars01White", "crushedCars02White"):
        with pytest.raises(fronts.UnknownFront):
            fronts.front(name)


def test_rendered_table_only_matches_vehicles():
    from sdtdkit.poi import facing
    assert facing.rendered_front("@:Entities/Vehicles/Sedan/sedanPrefab.prefab") == (True, "north")
    assert facing.rendered_front("@:Entities/Vehicles/Car/car_parts_rampPrefab.prefab") == (False, None)
    assert facing.rendered_front("@:Entities/OutdoorDecor/wildWestWagonWheelFrontPrefab.prefab") == (False, None)
    assert facing.rendered_front(None) == (False, None)


def test_rotation_math():
    assert fronts.rot_back_to("cntToilet03", "east") == 1       # back north at 0 -> east after a quarter turn
    assert fronts.rot_back_to("sinkKitchen", "east") == 3
    assert fronts.rot_facing("oldChair1Brown", "north") == 2
    assert fronts.rot_facing("chairWood01", "north") == 0
    for name in ("cntToilet03", "fastFoodBoothBenchBrown", "chairWood01"):
        for side in fronts.SIDES:
            assert fronts.facing_at(name, fronts.rot_facing(name, side)) == side
            assert fronts.back_at(name, fronts.rot_back_to(name, side)) == side


def test_corner_symmetric_and_unsure():
    assert fronts.info("couchModernCorner")["backs"] == ["south", "east"]
    assert fronts.rot_back_to("couchModernCorner", ("north", "west")) == 2
    assert fronts.rot_facing("barStoolBrown", "east") == 0              # round: any rotation
    with pytest.raises(fronts.UnknownFront):
        fronts.front("cntDisplayCaseEmptyLeft")                         # vanilla and Place disagree
    with pytest.raises(fronts.UnknownFront):
        fronts.rot_back_to("cntToilet03", ("north", "west"))            # not a corner piece


def test_backwards_props_and_seats_are_flagged(tmp_path):
    from test_poi_design import _cfg, _findings, _room
    cfg = _cfg()
    import furnish
    from prefab_builder import Builder, paint

    def library(fixed):
        b = _room(Builder, paint)
        for tz in (4, 8, 12):                                  # reading tables with chairs both sides
            for x in (3, 4, 5, 6):
                b.put(x, 1, tz, "woodShapes:tableDynamic")
                if fixed:
                    furnish.face(b, x, 1, tz - 1, "oldChair1Brown", "north")
                    furnish.face(b, x, 1, tz + 1, "oldChair1Brown", "south")
                else:                                          # the shared table: oldChair1 faces south at 0
                    b.put(x, 1, tz - 1, "oldChair1Brown", furnish.FACING["north"])
                    b.put(x, 1, tz + 1, "oldChair1Brown", furnish.FACING["south"])
        for z in (3, 6, 9):                                    # toilets against the east wall
            if fixed:
                furnish.back_to(b, 14, 1, z, "cntToilet03", "east")
            else:
                b.put(14, 1, z, "cntToilet03", furnish.BACK_TO["east"])
        return b
    bad = _findings(cfg, library(False), tmp_path, "bad")
    assert "seat-facing-away" in bad and "prop-facing-wall" in bad
    assert bad["prop-facing-wall"]["blocks"] == ["cntToilet03"]
    good = _findings(cfg, library(True), tmp_path, "good")
    assert "seat-facing-away" not in good and "prop-facing-wall" not in good


def test_back_to_refuses_open_air(tmp_path):
    from test_poi_design import _cfg, _room
    _cfg()
    import furnish
    from prefab_builder import Builder, paint
    b = _room(Builder, paint)
    with pytest.raises(ValueError):
        furnish.back_to(b, 7, 1, 7, "cntToilet03", "north")
