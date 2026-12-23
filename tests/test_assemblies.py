"""Reading a mod's DLL for the game class its block classes inherit from (sdtdkit.assemblies). The DLLs in
data/station_mods are built from the .cs files beside them (src/build.sh)."""

import importlib
import os
import shutil
import struct
from pathlib import Path

import pytest

from sdtdkit import assemblies
from sdtdkit.assemblies import game_class, read_assembly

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


def test_read_assembly():
    game = "Assembly-CSharp"
    assert read_assembly(DATA / "StationMod.dll") == ("StationMod", {
        "<Module>": None,
        "BlockPlainBench": (game, "BlockForge"),
        "StationMod.AdvancedWorkbench": (game, "BlockWorkstation"),
        "StationMod.BlockMegaBench": ("StationMod", "StationMod.AdvancedWorkbench"),
        "StationMod.SmokeHouse": (game, "BlockCampfire"),
        "StationMod.BeeHouse": (game, "BlockCollector"),
        "StationMod.Statue": (game, "Block"),
        "StationMod.Shelf`1": (game, "Block"),
        "StationMod.BookShelf": None,                    # a generic parent
        "StationMod.Outer": ("mscorlib", "System.Object"),
        "StationMod.Outer+Statue": (game, "BlockWorkstation"),
    })
    add_on = read_assembly(DATA / "AddOnMod.dll").parents
    assert add_on["AddOnMod.GiantBench"] == ("StationMod", "StationMod.AdvancedWorkbench")
    assert add_on["AddOnMod.InnerBench"] == ("StationMod", "StationMod.Outer+Statue")
    assert add_on["AddOnMod.Holder+Deep+Bench"] == ("AddOnMod", "AddOnMod.GiantBench")
    bridge = read_assembly(BRIDGE)                       # a bigger one, built by the kit
    assert bridge.name == "AgentBridge" and len(bridge.parents) > 10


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
    ("Workstation, assembly-csharp", "BlockWorkstation"),               # .NET ignores case in assembly names
    ("StationMod.AdvancedWorkbench, stationmod", "BlockWorkstation"),
    ("StationMod.advancedworkbench, StationMod", None),                 # but not in class names
    ("StationMod.Outer+Statue, StationMod", "BlockWorkstation"),        # nested
    ("AddOnMod.InnerBench, AddOnMod", "BlockWorkstation"),
    ("AddOnMod.Holder+Deep+Bench, AddOnMod", "BlockWorkstation"),
    ("StationMod.GiantBench, StationMod", None),                        # another mod's class
    ("StationMod.Outer, StationMod", None),                             # not from the game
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
    if hasattr(os, "mkfifo"):
        os.mkfifo(dll)                                   # reading it would wait for ever
        assert game_class(bench, "Block", mods) is None


def test_another_mods_class_by_the_same_name(mods, tmp_path):
    """Each class comes from the assembly that is named, whatever other mods define."""
    other = tmp_path / "0-Other"                         # Decoy.dll: StationMod's classes by other parents
    other.mkdir()
    shutil.copy(DATA / "Decoy.dll", other)
    decoy = read_assembly(other / "Decoy.dll")
    assert decoy.name == "Decoy" and decoy.parents["StationMod.AdvancedWorkbench"] == ("Assembly-CSharp", "Block")
    assert "StationMod.BlockAdvancedWorkbench" in decoy.parents
    for value, expected in (("StationMod.AdvancedWorkbench, StationMod", "BlockWorkstation"),
                            ("AddOnMod.GiantBench, AddOnMod", "BlockWorkstation"),
                            ("StationMod.AdvancedWorkbench, Decoy", "Block")):
        assert game_class(value, "Block", [other, *mods]) == expected


def test_a_dll_rebuilt_meanwhile(mods, monkeypatch):
    """A lookup reads each DLL once, so one replaced during it can't leave the lookup between two versions."""
    reads = []
    monkeypatch.setattr(assemblies, "read_assembly", lambda f: reads.append(f) or read_assembly(f))
    assert game_class("AddOnMod.GiantBench, AddOnMod", "Block", mods) == "BlockWorkstation"
    assert len(reads) == len(set(reads)) == 2


def test_files_that_are_not_net_dlls(tmp_path):
    f = tmp_path / "x.dll"
    good = (DATA / "StationMod.dll").read_bytes()
    pe = struct.unpack_from("<I", good, 0x3C)[0]
    native = bytearray(good)
    native[pe + 24 + 96 + 14 * 8:pe + 24 + 96 + 15 * 8] = bytes(8)      # no .NET header
    assert read_assembly(f) is None
    for data in (b"", b"MZ", b"not a dll" * 40, bytes(native), good[:700]):
        f.write_bytes(data)
        assert read_assembly(f) is None
    for cut in range(0, len(good), 31):                  # damaged anywhere: some answer, no exception
        for data in (good[:cut], good[:cut] + b"\xff" * 8 + good[cut + 8:], good[:cut] + bytes(4) + good[cut + 4:]):
            f.write_bytes(data)
            read_assembly(f)


def test_unoptimized_metadata(tmp_path):
    good = (DATA / "StationMod.dll").read_bytes()
    assert good.count(b"#~\0\0") == 1
    f = tmp_path / "x.dll"
    f.write_bytes(good.replace(b"#~\0\0", b"#-\0\0"))
    assert read_assembly(f) == read_assembly(DATA / "StationMod.dll")


def test_the_games_own_dll():
    """The game's DLL is large enough for the wide indexes, and its stations are the four the kit knows."""
    from sdtdkit import config
    from sdtdkit.decompile import managed_dir
    try:
        dll = managed_dir(config.load()) / "Assembly-CSharp.dll"
    except Exception as e:                               # no install on this machine
        pytest.skip(f"no game install configured: {e}")
    parents = read_assembly(dll).parents
    assert len(parents) > 3000 and parents["BlockWorkstation"] == ("Assembly-CSharp", "BlockParticle")

    def up(name):
        while name:
            yield name
            name = (parents.get(name) or (None, None))[1]
    design = importlib.import_module("sdtdkit.poi.design")
    stations = {n for n in parents if {"BlockWorkstation", "BlockCollector"} & set(up(n))}
    assert stations == {"Block" + c for c in design.LIVE_WORKSTATION_CLASSES}
