"""Reading a mod's DLL for the game class its block classes inherit from (sdtdkit.assemblies). The DLLs in
data/station_mods are built from the .cs files beside them (src/build.sh)."""

import importlib
import shutil
import struct
from pathlib import Path

import pytest

from sdtdkit.assemblies import game_class, type_parents

DATA = Path(__file__).parent / "data/station_mods"
BRIDGE = Path(__file__).parents[1] / "bridge/AgentBridge/AgentBridge.dll"


@pytest.fixture()
def mods(tmp_path):
    out = []
    for name in ("AddOnMod", "StationMod"):              # the add-on first: load order doesn't matter
        (tmp_path / name).mkdir()
        shutil.copy(DATA / f"{name}.dll", tmp_path / name)
        out.append(tmp_path / name)
    return out


def test_type_parents():
    assert type_parents(DATA / "StationMod.dll") == {
        "<Module>": None,
        "BlockPlainBench": ("BlockForge", False),
        "StationMod.AdvancedWorkbench": ("BlockWorkstation", False),
        "StationMod.BlockMegaBench": ("StationMod.AdvancedWorkbench", True),
        "StationMod.SmokeHouse": ("BlockCampfire", False),
        "StationMod.BeeHouse": ("BlockCollector", False),
        "StationMod.Statue": ("Block", False),
        "StationMod.Shelf`1": ("Block", False),
        "StationMod.BookShelf": None,                    # a generic parent
        "StationMod.Outer": ("System.Object", False),    # and not its nested Statue
    }
    assert type_parents(DATA / "AddOnMod.dll")["AddOnMod.GiantBench"] == ("StationMod.AdvancedWorkbench", False)
    bridge = type_parents(BRIDGE)                        # a bigger one, built by the kit
    assert len(bridge) > 10 and all(name.isprintable() for name in bridge)


@pytest.mark.parametrize("value, expected", [
    ("Workstation", "BlockWorkstation"),                 # the game's own, however it is written
    ("BlockWorkstation", "BlockWorkstation"),
    ("Workstation, Assembly-CSharp", "BlockWorkstation"),
    ("StationMod.AdvancedWorkbench, StationMod", "BlockWorkstation"),
    ("StationMod.AdvancedWorkbench,StationMod, Version=1.0.0.0, Culture=neutral", "BlockWorkstation"),
    ("StationMod.MegaBench, StationMod", "BlockWorkstation"),           # the prefix goes on the class, two levels up
    ("StationMod.SmokeHouse, StationMod", "BlockCampfire"),
    ("StationMod.BeeHouse, StationMod", "BlockCollector"),
    ("PlainBench, StationMod", "BlockForge"),            # no namespace
    ("AddOnMod.GiantBench, AddOnMod", "BlockWorkstation"),              # through another mod's class
    ("StationMod.Statue, StationMod", "Block"),
    ("AddOnMod.BigStatue, AddOnMod", "Block"),
    ("StationMod.BookShelf, StationMod", None),
    ("StationMod.Missing, StationMod", None),
    ("Workstation, StationMod", None),                   # that mod has no class by the name
    ("", None),
])
def test_game_class(mods, value, expected):
    assert game_class(value, "Block", mods) == expected


def test_only_dlls_the_game_loads(mods, tmp_path):
    bench = "StationMod.AdvancedWorkbench, StationMod"
    assert game_class(bench, "Block") is None
    assert game_class(bench, "Block", [tmp_path / "gone"]) is None
    dll = tmp_path / "StationMod/StationMod.dll"
    dll.rename(dll.with_name("Renamed.DLL"))             # .NET goes by the name inside
    assert game_class(bench, "Block", mods) == "BlockWorkstation"
    (tmp_path / "StationMod/bin").mkdir()
    dll.with_name("Renamed.DLL").rename(tmp_path / "StationMod/bin/StationMod.dll")
    assert game_class(bench, "Block", mods) is None      # not right in the mod's folder


def test_files_that_are_not_net_dlls(tmp_path):
    f = tmp_path / "x.dll"
    good = (DATA / "StationMod.dll").read_bytes()
    pe = struct.unpack_from("<I", good, 0x3C)[0]
    native = bytearray(good)
    native[pe + 24 + 96 + 14 * 8:pe + 24 + 96 + 15 * 8] = bytes(8)      # no .NET header
    assert type_parents(f) == {}
    for data in (b"", b"MZ", b"not a dll" * 40, bytes(native), good[:700]):
        f.write_bytes(data)
        assert type_parents(f) == {}
    for cut in range(0, len(good), 97):                  # damaged anywhere: some answer, no exception
        f.write_bytes(good[:cut])
        type_parents(f)
        f.write_bytes(good[:cut] + b"\xff" * 8 + good[cut + 8:])
        type_parents(f)


def test_the_games_own_dll():
    """The game's DLL is large enough for the wide indexes, and its stations are the four the kit knows."""
    from sdtdkit import config
    from sdtdkit.decompile import managed_dir
    try:
        dll = managed_dir(config.load()) / "Assembly-CSharp.dll"
    except Exception as e:                               # no install on this machine
        pytest.skip(f"no game install configured: {e}")
    parents = type_parents(dll)
    assert len(parents) > 3000 and parents["BlockWorkstation"] == ("BlockParticle", True)

    def up(name):
        while name:
            yield name
            name = (parents.get(name) or (None,))[0]
    design = importlib.import_module("sdtdkit.poi.design")
    stations = {n for n in parents if {"BlockWorkstation", "BlockCollector"} & set(up(n))}
    assert stations == {"Block" + c for c in design.LIVE_WORKSTATION_CLASSES}
