"""Props, doors, windows and sinks against walls and counters that aren't full blocks (scripts/surfaces.py, the furnish
placers built on it and the design checks). Most need a configured game install and are skipped without one; the grids
themselves ship with the kit."""

import sys
from pathlib import Path

import numpy as np
import pytest

from sdtdkit.poi import scripts

sys.path.insert(0, str(Path(scripts.__file__).parent))     # the scripts import each other as top-level modules

from test_poi_design import _findings, _room, kit  # noqa: E402, F401  (kit is a fixture)

HALF, PLATE, LOGS = "woodShapes:cubeHalf", "woodShapes:plate", "woodShapes:logsWall01"
DOOR, GLASS_DOOR = "interiorHouseDoorWhite", "commercialGlassDoor"


def _wall(kit, name="woodShapes:cube", side=None):
    """The test room with a wall across it at z 7; side: where a half-thick one's solid half is."""
    import shapes
    _, Builder, paint, _ = kit
    b = _room(Builder, paint)
    b.fill(1, 1, 7, 14, 4, 7, name, shapes.rot_toward(name, side) if side else 0)
    return b


def test_surface_depths(kit):
    import shapes
    import surfaces
    b = _wall(kit, HALF, "north")
    assert surfaces.surface(b, 5, 2, 7, "north").flush == 1
    back = surfaces.surface(b, 5, 2, 7, "south")
    assert back.near == back.far == 0.5 and back.flush == 0
    assert surfaces.surface(b, 5, 2, 9, "south").open == 1             # air
    r = shapes.rot_toward("cubeHalf", "bottom")
    assert surfaces.reach(HALF, r) == {"top": 0.5, "bottom": 0, "north": 0, "south": 0, "east": 0, "west": 0}
    assert surfaces.reach("nosuch:shape")["top"] == 0                  # unknown: counts as full


def test_grids_agree_with_the_shape_boxes_at_every_rotation():
    import surfaces
    import shapes
    for name in ("cubeHalf", "ramp", "plate", "windowTrim", "crown", "logsWall01", "cubeQuarter"):
        for rot in range(24):
            v = np.argwhere(surfaces.solid("woodShapes:" + name, rot))
            lo, hi = np.clip(shapes.box(name, rot), 0, 1)                 # a moulding's ends reach past its cell
            assert np.abs(v.min(0) / surfaces.N - lo).max() < 0.05, (name, rot)
            assert np.abs((v.max(0) + 1) / surfaces.N - hi).max() < 0.05, (name, rot)


def test_wall_props_keep_to_the_flush_side(kit, tmp_path):
    cfg, _, _, f = kit
    import fronts
    b = _wall(kit, HALF, "north")
    f.back_to(b, 4, 2, 8, "keyRackWood01", "south")                    # the solid side
    with pytest.raises(ValueError, match="0.50 blocks off the wall"):
        f.back_to(b, 4, 2, 6, "keyRackWood01", "north")
    assert b.is_air(4, 2, 6)
    f.back_to(b, 6, 1, 6, "elevatorOutsideButtonPanel", "north")       # has a variant made for it
    assert b.name(6, 1, 6) == "elevatorOutsideButtonPanelHalfBlock"
    assert "hanging-off-wall" not in _findings(cfg, b, tmp_path, "flush")
    b.put(4, 2, 6, "keyRackWood01", fronts.rot_back_to("keyRackWood01", "north"))
    assert _findings(cfg, b, tmp_path, "off")["hanging-off-wall"]["cells"] == [(4, 2, 6)]


def test_key_rack_refusal_leaves_the_door_alone(kit):
    f = kit[3]
    b = _wall(kit, HALF, "north")
    door, _ = f.door(b, 10, 1, 7, DOOR, "north")
    before = b.blocks.copy()
    with pytest.raises(ValueError, match="off the wall"):
        f.gated_door(b, door, (4, 2, 6), "north", 1)
    assert (b.blocks == before).all()


def test_nothing_stands_over_a_half_block(kit, tmp_path):
    cfg, Builder, paint, f = kit
    import shapes
    b = _room(Builder, paint)
    b.put(5, 1, 5, HALF, shapes.rot_toward("cubeHalf", "bottom"))
    b.put(9, 1, 5, HALF, shapes.rot_toward("cubeHalf", "top"))
    assert not f.free_floor(b, 5, 2, 5) and f.free_floor(b, 9, 2, 5)
    with pytest.raises(ValueError, match="hover 0.50"):
        f.face(b, 5, 2, 5, "cntCashRegisterRandomLootHelper", "south")
    f.face(b, 9, 2, 5, "cntCashRegisterRandomLootHelper", "south")
    assert "floating-on-slab" not in _findings(cfg, b, tmp_path, "top")
    b.put(5, 2, 5, "cntCashRegisterRandomLootHelper", 0)
    assert _findings(cfg, b, tmp_path, "low")["floating-on-slab"]["cells"] == [(5, 2, 5)]


@pytest.mark.parametrize("wall", [HALF, PLATE, LOGS])
@pytest.mark.parametrize("name", [DOOR, GLASS_DOOR])
def test_door_takes_the_turn_that_seals(kit, tmp_path, wall, name):
    cfg, _, _, f = kit
    import surfaces
    for side in ("north", "south"):
        if wall == LOGS and side == "south":
            continue
        b = _wall(kit, wall, side if wall != LOGS else None)
        at, full = f.door(b, 7, 1, 7, name, "south")
        assert not full and not surfaces.door_gaps(b, *at)
        assert "door-seen-past" not in _findings(cfg, b, tmp_path, "sealed")


def test_door_turned_the_wrong_way_is_found(kit, tmp_path):
    cfg, _, _, f = kit
    import surfaces
    b = _wall(kit, PLATE, "north")
    at, _ = f.door(b, 7, 1, 7, DOOR, "south")
    rot = b.rot(*at)
    b.put(*at, "air")
    b.put(*at, DOOR, (rot + 2) % 4)
    assert set(surfaces.door_gaps(b, *at)) == {"east", "west", "top"}
    assert _findings(cfg, b, tmp_path, "turned")["door-seen-past"]["cells"] == [at]


def test_door_beside_a_window_and_seal(kit):
    f = kit[3]
    b = _wall(kit)
    b.fill(8, 1, 7, 8, 2, 7, "woodShapes:window01")
    before = b.blocks.copy()
    for seal in (False, True):
        with pytest.raises(ValueError, match="window"):
            f.door(b, 7, 1, 7, DOOR, "south", seal=seal)
        assert (b.blocks == before).all()
    b = _wall(kit, HALF, "north")
    b.fill(6, 1, 7, 6, 2, 7, PLATE, 8)                                 # one jamb on each face: no turn seals
    with pytest.raises(ValueError, match="whichever way"):
        f.door(b, 7, 1, 7, DOOR, "south")
    at, full = f.door(b, 7, 1, 7, DOOR, "south", seal=True)
    assert (6, 1, 7) in full and b.name(6, 1, 7) == "woodShapes:cube"


def test_double_door_turns_to_the_solid_side(kit):
    f = kit[3]
    import surfaces
    for side in ("north", "south"):
        b = _wall(kit, HALF, side)
        at = f.double_door(b, (6, 7), (7, 7), 1, DOOR)
        assert not surfaces.door_gaps(b, *at)


def test_window_meets_a_round_log_wall(kit, tmp_path):
    cfg, _, _, f = kit
    pane = "woodShapes:windowStoreFourSidedFull"
    b = _wall(kit, LOGS)
    b.put(7, 2, 7, pane, 0)                                            # at the round face: notches at the log ends
    assert _findings(cfg, b, tmp_path, "face")["window-off-wall"]["cells"] == [(7, 2, 7)]
    b.put(7, 2, 7, "woodShapes:window01", 0)
    assert "window-off-wall" not in _findings(cfg, b, tmp_path, "centred")
    b = _wall(kit, PLATE, "north")                                     # a centred pane has no plate beside it
    name, _ = f.window(b, (7, 2, 7), (8, 3, 7), "north", "woodShapes:window01")
    assert name == pane and b.name(8, 3, 7) == pane
    b = _wall(kit)
    assert f.window(b, (7, 2, 7), (8, 3, 7), "north")[0] == "woodShapes:window01"


def test_sinks_go_in_their_own_hole(kit, tmp_path):
    cfg, _, _, f = kit
    b = _wall(kit)
    f.sink(b, 3, 1, 6, "north")
    f.sink(b, 6, 1, 6, "north", "counterMountedSinkCommercial")
    assert "sink-misfit" not in _findings(cfg, b, tmp_path, "fits")
    with pytest.raises(ValueError, match="open round it"):             # a round basin in a square hole
        f.sink(b, 9, 1, 6, "north", "counterMountedSinkCommercial", "cntCounterHollowCabinet")
    assert b.is_air(9, 1, 6) and b.is_air(9, 2, 6)
    with pytest.raises(ValueError, match="no hole"):
        f.sink(b, 9, 1, 6, "north", counter="woodShapes:cube")
    b.put(9, 1, 6, "cntCounterHollowCabinet", 0)
    b.put(9, 2, 6, "counterMountedSinkCommercial", 0)
    b.put(11, 1, 6, "woodShapes:cube", 0)
    b.put(11, 2, 6, "sinkKitchen", 0)
    assert sorted(_findings(cfg, b, tmp_path, "wrong")["sink-misfit"]["cells"]) == [(9, 2, 6), (11, 2, 6)]


def test_faults_reads_a_builder_and_the_saved_prefab_alike(kit, tmp_path):
    cfg = kit[0]
    import surfaces
    from sdtdkit.poi.design import _Grid
    b = _wall(kit, PLATE, "north")
    b.put(7, 1, 7, "air")
    b.put(7, 2, 7, "air")
    b.put(7, 1, 7, DOOR, 2)
    b.put(3, 2, 6, "keyRackWood01", 2)
    b.save(str(tmp_path / "same"))
    mine = surfaces.faults(b)
    assert [e[0] for e in mine["doors"]] == [(7, 1, 7)] and [e[0] for e in mine["off_wall"]] == [(3, 2, 6)]
    assert _Grid(cfg, Path(tmp_path / "same")).surface_faults() == mine


class _Modded:
    """The game with a mod's changes to some blocks' properties."""

    def __init__(self, game, **changes):
        self._game, self._changes = game, changes

    def __getattr__(self, name):
        return getattr(self._game, name)

    def props(self, name):
        return {**self._game.props(name), **self._changes.get(name, {})}

    def multidim(self, name):
        dim = self.props(name).get("MultiBlockDim")
        return tuple(int(v) for v in dim.split(",")) if dim else None


def test_grids_need_no_game():
    """In a process with no game or kit config, as on CI: the shape grids load and turn."""
    import os
    import subprocess
    code = "import surfaces; print(surfaces.reach('woodShapes:cubeHalf', 0)['top'])"
    env = {k: v for k, v in os.environ.items() if k not in ("SEVEN_DAYS_TO_DIE", "SDTDKIT_MODS")}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env={**env, "PYTHONPATH": str(Path(scripts.__file__).parent), "SDTD_KIT_CONFIG": os.devnull})
    assert r.stdout.strip() == "0.5", r.stderr


def test_a_half_block_variant_measures_as_touching(kit):
    f = kit[3]
    import surfaces
    for name, wall in (("HalfBlock", HALF), ("TenthBlock", PLATE)):
        b = _wall(kit, wall, "north")
        f.back_to(b, 6, 1, 6, "elevatorOutsideButtonPanel", "north")
        assert b.name(6, 1, 6) == "elevatorOutsideButtonPanel" + name
        g = surfaces.back_gap(b, 6, 1, 6, b.name(6, 1, 6), b.rot(6, 1, 6))
        assert abs(g.near) < surfaces.FLUSH and not g.short
        assert not surfaces.faults(b)["off_wall"]


def test_every_gate_control_keeps_to_the_wall(kit, tmp_path):
    cfg, _, _, f = kit
    import fronts
    import surfaces
    game = _wall(kit).game
    controls = [n for n in game.blocks if n.startswith(("keyRack", "powerSwitch", "pushButtonSwitch"))]
    assert {*f.KEY_RACKS, *f.SWITCHES, "pushButtonSwitch01"} <= set(controls)
    for name in controls:
        b = _wall(kit, HALF, "north")
        door, _ = f.door(b, 10, 1, 7, DOOR, "north")
        with pytest.raises(ValueError, match="off the wall"):
            f.gated_door(b, door, (4, 2, 6), "north", 1, name)
        b.put(4, 2, 6, name, fronts.rot_back_to(name, "north"))
        assert [e[0] for e in surfaces.faults(b)["off_wall"]] == [(4, 2, 6)], name
    assert _findings(cfg, b, tmp_path, "switch")["hanging-off-wall"]["cells"] == [(4, 2, 6)]


@pytest.mark.parametrize("name", ["lanternOld_01", "cntToilet03", "cntFileCabinetTallRandomLootHelper", "utilitySink",
                                  "controlPanelBase01", "cntBagsRandomLootHelper"])
def test_what_stands_doesnt_hover_whatever_is_behind_it(kit, tmp_path, name):
    cfg, _, _, f = kit
    import fronts
    import shapes
    b = _wall(kit)
    b.fill(3, 1, 6, 8, 1, 6, HALF, shapes.rot_toward("cubeHalf", "bottom"))
    with pytest.raises(ValueError, match="hover 0.50"):
        f.back_to(b, 5, 2, 6, name, "north")
    b.put(5, 2, 6, name, fronts.rot_back_to(name, "north"))
    found = _findings(cfg, b, tmp_path, "over")["floating-on-slab"]
    assert found["cells"] == [(5, 2, 6)]
    assert found["severity"] == ("info" if name.startswith("cntBags") else "warn")      # vanilla leaves bags so


def test_a_prop_turned_45_degrees_hovers_too(kit):
    import shapes
    import surfaces
    b = _wall(kit)
    b.put(5, 1, 5, HALF, shapes.rot_toward("cubeHalf", "bottom"))
    b.put(5, 2, 5, "lanternOld_01", 25)
    assert [e[0] for e in surfaces.faults(b)["hovering"]] == [(5, 2, 5)]


def test_wall_props_over_a_counter_dont_hover(kit):
    import fronts
    import shapes
    import surfaces
    b = _wall(kit)
    b.fill(3, 1, 6, 8, 1, 6, HALF, shapes.rot_toward("cubeHalf", "bottom"))
    for x, name in ((3, "keyRackWood01"), (4, "powerSwitch01"), (5, "lanternOld_02"), (6, "cntMedicineCabinetClosedRandomLootHelper")):
        b.put(x, 2, 6, name, fronts.rot_back_to(name, "north"))
    assert not surfaces.faults(b)["hovering"] and not surfaces.faults(b)["off_wall"]


def test_seal_that_fails_changes_nothing(kit):
    f = kit[3]
    b = _wall(kit, PLATE, "north")
    for y in (1, 2):                                                   # one jamb stands a cell in front of the wall
        b.put(6, y, 7, "air")
        b.put(6, y, 8, HALF, 8)
        b.put(8, y, 7, PLATE, 8)
    before = [a.copy() for a in (b.blocks, b.textures, b.damage)]
    with pytest.raises(ValueError, match="looked past"):
        f.door(b, 7, 1, 7, DOOR, "south", seal=True)
    assert all((x == y).all() for x, y in zip(before, (b.blocks, b.textures, b.damage)))


def test_a_mods_unmeasured_sink_is_left_alone(kit):
    import surfaces
    b = _wall(kit)
    b.put(9, 1, 6, "cntCounterHollowCabinet", 0)
    b.put(9, 2, 6, "sinkKitchen", 0)
    b.game = _Modded(b.game, sinkKitchen={"Model": "#@modfolder:Resources/sinks.unity3d?MySink"})
    assert surfaces.sink_fit(b, 9, 2, 6) is None and not surfaces.faults(b)["sinks"]


def test_a_mods_moved_door_is_measured_again(kit):
    import surfaces
    b = _wall(kit, PLATE, "north")
    b.put(7, 1, 7, "air")
    b.put(7, 2, 7, "air")
    b.put(7, 1, 7, DOOR, 0)
    assert surfaces.door_gaps(b, 7, 1, 7) == {}
    game = b.game
    b.game = _Modded(game, **{DOOR: {"ModelOffset": "0,0.5,-0.8"}})
    assert set(surfaces.door_gaps(b, 7, 1, 7)) >= {"east", "west"}
    b.game = game
    assert surfaces.door_gaps(b, 7, 1, 7) == {}


def test_window_past_the_edge_is_refused_whole(kit):
    f = kit[3]
    b = _wall(kit)
    b.fill(0, 1, 7, 15, 4, 7, "woodShapes:cube")
    before = b.blocks.copy()
    with pytest.raises(ValueError, match="outside the prefab"):
        f.window(b, (14, 2, 7), (16, 2, 7), "north")
    assert (b.blocks == before).all()


def test_a_trailer_doors_own_slit_isnt_reported(kit):
    import surfaces
    b = _wall(kit)                                                     # full blocks all round: nothing left to close
    for y in (1, 2):
        b.put(7, y, 7, "air")
    b.put(7, 1, 7, "trailerDoorWhite", 0)
    assert surfaces.door_gaps(b, 7, 1, 7) == {}
    b = _wall(kit, PLATE, "north")                                     # a plate at the far face is a real gap
    for y in (1, 2):
        b.put(7, y, 7, "air")
    b.put(7, 1, 7, "trailerDoorWhite", 0)
    assert set(surfaces.door_gaps(b, 7, 1, 7)) == {"east", "west", "top"}


def test_a_rebuilt_table_is_read_again(kit, tmp_path, monkeypatch):
    """The rebuild swaps a new surfaces.npz in under a process that has the old one loaded."""
    import surfaces
    from sdtdkit.poi import catalog
    live = tmp_path / "surfaces.npz"
    live.write_bytes(surfaces._PATH.read_bytes())
    monkeypatch.setattr(surfaces, "_PATH", live)
    b = _wall(kit, PLATE, "north")
    b.fill(7, 1, 7, 7, 2, 7, "air")
    assert surfaces.reach(HALF, 0)["top"] == 0.5
    with np.load(live) as f:
        data = dict(f)
    data["voxels"] = np.full_like(data["voxels"], 0xFF)                # every shape solid throughout

    def rebuilt(_cfg, _args, out):
        np.savez_compressed(out, **data)
    monkeypatch.setattr(catalog, "_shape_geometry", rebuilt)
    size = live.stat().st_size
    with open(live, "rb") as held:                                     # someone halfway through the old one
        catalog.build_surfaces(None, [], live)
        assert len(held.read()) == size
    assert [p.name for p in tmp_path.iterdir()] == ["surfaces.npz"]
    assert surfaces.reach(HALF, 0)["top"] == 0
    assert surfaces.door_gaps(b, 7, 1, 7, "oldWoodDoor", 2) == {}      # a door not looked up before
    monkeypatch.undo()
    assert surfaces.reach(HALF, 0)["top"] == 0.5


def test_unitypy_is_held_at_one_version(tmp_path, monkeypatch):
    """Both scripts that read the game's bundles name the UnityPy they were tested with; uv takes the newest otherwise."""
    from types import SimpleNamespace
    from sdtdkit import poi
    from sdtdkit.poi import catalog
    ran = []

    def run(cmd, **_):
        ran.append(cmd)
        return SimpleNamespace(returncode=1, stdout="", stderr="")
    monkeypatch.setattr(poi.subprocess, "run", run)
    monkeypatch.setattr(poi, "_env", lambda cfg: {})
    monkeypatch.setattr(poi, "find", lambda cfg, src: tmp_path / src)
    cfg = SimpleNamespace(tool=lambda name: name)
    assert poi.render(cfg, "a", str(tmp_path / "a.png"))["stage"] == "build_scene"
    with pytest.raises(poi.PrefabError):
        catalog._shape_geometry(cfg, [], tmp_path / "geo.json")
    assert [Path(c[c.index("-I") + 1]).name for c in ran] == ["build_scene.py", "shape_geometry.py"]
    for cmd in ran:
        assert [p for p in cmd if p.startswith("UnityPy")] == [poi.UNITYPY]
    assert "==" in poi.UNITYPY


def _state(b):
    return ([getattr(b, k).copy() for k in ("blocks", "density", "damage", "textures", "water")],
            [dict(getattr(b, k)) for k in ("canvases", "reserved", "children_of", "triggers")])


def _sink_in_the_wrong_hole(f, b):
    b.put(4, 1, 6, "cntCounterHollowCabinet", 0, damage=43)
    return lambda: f.sink(b, 4, 1, 6, "north", "counterMountedSinkCommercial", "cntCounterHollowCabinet")


def _key_rack_in_a_taken_cell(f, b):
    door, _ = f.door(b, 10, 1, 7, DOOR, "south")
    b.put(3, 1, 6, "cntToilet03", 0)
    b.put(6, 1, 6, "cntDeskMetalGreyRandomLootHelper", 0)
    return lambda: f.gated_door(b, door, b.children_of[(6, 1, 6)][0], "north", 1)


def _half_at(b, x, y, z):
    """Fill a cell with the other half of a desk whose parent stands beside it."""
    b.put(x + 1, y, z, "cntDeskMetalGreyRandomLootHelper", 0)
    assert b.reserved[(x, y, z)] == (x + 1, y, z)


def _desk_with_its_monitors_cell_taken(f, b):
    import random
    _half_at(b, 6, 2, 4)
    return lambda: f.desk(b, random.Random(1), 6, 1, 4, "north", monitor=True)


def _stairs_into_something_wide(f, b):
    _half_at(b, 4, 3, 4)                                               # in the way of the third step
    return lambda: f.stair_flight(b, 4, 1, 2, "north", 4)


@pytest.mark.parametrize("case", [_sink_in_the_wrong_hole, _key_rack_in_a_taken_cell, _desk_with_its_monitors_cell_taken,
                                  _stairs_into_something_wide])
def test_a_refused_placement_changes_nothing(kit, case):
    b = _wall(kit)
    place = case(kit[3], b)
    before = _state(b)
    with pytest.raises(ValueError):
        place()
    now = _state(b)
    assert all((x == y).all() for x, y in zip(before[0], now[0])) and before[1] == now[1]


def test_no_window_right_beside_a_door(kit):
    f = kit[3]
    import surfaces
    b = _wall(kit)
    f.door(b, 7, 1, 7, DOOR, "south")
    before = b.blocks.copy()
    with pytest.raises(ValueError, match="beside the door at"):
        f.window(b, (8, 1, 7), (8, 2, 7), "south", "woodShapes:windowCentered")
    assert (b.blocks == before).all()
    f.window(b, (9, 1, 7), (9, 2, 7), "south")                         # with a wall block between
    assert not surfaces.faults(b)["doors"]


def test_loose_gates_go_in_any_wall(kit):
    f = kit[3]
    b = _wall(kit)
    assert f.double_door(b, (6, 7), (7, 7), 1, "chainlinkFenceDoor") and b.name(7, 1, 7) != "air"
    f.door(b, 11, 1, 7, "jailDoorWhite", "south")


def test_blocks_named_in_the_placers_docs_exist(kit):
    import re
    f = kit[3]
    game = _wall(kit).game
    named = {n for d in (f.sink, f.window, f.door) for n in re.findall(r"\w+Shapes:\w+", d.__doc__)}
    assert "woodShapes:plateCounterSquareHole" in named and all(game.exists(n) for n in named)


def test_door_out_of_a_thin_wall_is_found(kit, tmp_path):
    cfg, _, _, f = kit
    import surfaces
    b = _wall(kit, "woodShapes:cubeHalfCentered")
    b.clear(7, 1, 7, 7, 2, 7)
    b.put(7, 1, 7, "oldWoodDoor", 0)
    assert surfaces.door_proud(b, 7, 1, 7) == 0.25
    found = _findings(cfg, b, tmp_path, "proud")
    assert found["door-out-of-wall"]["cells"] == [(7, 1, 7)] and "door-seen-past" not in found
    for side in ("north", "south"):                                    # furnish.door keeps its frame in the wall
        b = _wall(kit, HALF, side)
        at, _ = f.door(b, 7, 1, 7, "oldWoodDoor", "south")
        assert surfaces.door_proud(b, *at) == 0
    assert "door-out-of-wall" not in _findings(cfg, b, tmp_path, "in")


def test_a_half_block_is_no_table(kit, tmp_path):
    cfg, _, _, f = kit
    import shapes
    import surfaces
    b = _wall(kit)
    b.fill(4, 1, 4, 5, 1, 4, HALF, shapes.rot_toward("cubeHalf", "top"))
    b.put(4, 2, 4, "woodShapes:cube")                                  # what stands on it hangs with it
    assert _findings(cfg, b, tmp_path, "bare")["hanging-in-air"]["cells"] == [(4, 1, 4)]
    b.clear(4, 1, 4, 5, 2, 4)
    b.fill(4, 1, 6, 5, 1, 6, HALF, shapes.rot_toward("cubeHalf", "top"))
    assert not surfaces.floating(b)                                    # a shelf on the wall behind it


@pytest.mark.parametrize("size", [(1, 1), (3, 1), (1, 2), (2, 2), (5, 3)])
def test_table_stands_on_legs_at_its_corners(kit, tmp_path, size):
    cfg, _, paint, f = kit
    import surfaces
    b = _wall(kit)
    w, d = size
    f.table(b, 4, 2, 3 + w, 1 + d, 1, tex=paint(11), top=66)
    assert not surfaces.floating(b)
    grid = np.concatenate([np.concatenate([surfaces.solid(b.name(x, 1, z), b.rot(x, 1, z)) for z in range(2, 2 + d)], 2)
                           for x in range(4, 4 + w)], 0)
    n = surfaces.N
    assert grid[:, -1].all()                                           # one unbroken top
    feet = grid[:, 0]
    for x in (slice(0, n // 4), slice(-n // 4, None)):
        for z in (slice(0, n // 4), slice(-n // 4, None)):
            assert feet[x, z].any(), size
    if w > 1 and d > 1:                                                # and only there
        assert not feet[n // 4:-n // 4].any() and not feet[:, n // 4:-n // 4].any()
    with pytest.raises(ValueError, match="taken by"):
        f.table(b, 4, 2, 4, 2, 1)


def test_level_post_on_a_slope_hangs(kit, tmp_path):
    cfg = kit[0]
    import shapes
    b = _wall(kit)
    b.put(5, 1, 4, "woodShapes:wedge60Tip", shapes.rot_facing("wedge60Tip", "north"))
    b.put(5, 2, 4, "woodShapes:cubeQuarterCenter")
    assert _findings(cfg, b, tmp_path, "slope")["hanging-in-air"]["cells"] == [(5, 2, 4)]
    b.put(5, 1, 4, "woodShapes:cube")
    assert "hanging-in-air" not in _findings(cfg, b, tmp_path, "level")
