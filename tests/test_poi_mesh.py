"""`poi mesh` (sdtdkit.poi.mesh): reading .mesh files, and building them with the agent client. The game is played by a
fake bridge here; needs a configured game install for the vanilla prefabs, skipped without one."""

import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from sdtdkit import agentclient, bridge, config, mods
from sdtdkit.poi import mesh
from sdtdkit.poi.analyze import MODS, PrefabError, lint

SMALL = "lot_countryres_15"


def _mesh(version=7, triangles=1, signs=0, name=b"0,0"):
    """A .mesh as SimpleMeshFile.WriteGameObject writes it, or an older version."""
    out = struct.pack("<iBh", mesh.MAGIC, version, 1)
    if version > 1:
        out += bytes([len(name)]) + name
    points = [(-5, 0, 2), (5, 0, 2), (5, 9, -3)]
    out += struct.pack("<I", 3)
    for p in points:
        out += struct.pack("<3f", *p) if version >= 6 else struct.pack("<3h", *(100 * c for c in p))
    out += struct.pack("<I", 3) + bytes(3 * (4 + 2 * (version > 2) + (version > 3) + (version > 4)))
    out += struct.pack("<I", 3 * triangles) + struct.pack("<3H", 0, 1, 2) * triangles
    sign = struct.pack("<H10f?", 2, *range(10), False) + b"\x04mine" + bytes(16) + b"\0\0\x01"
    return out + (struct.pack("<H", signs) + sign * signs if version >= 7 else b"")


@pytest.mark.parametrize("version", range(1, 8))
def test_read(tmp_path, version):
    f = tmp_path / "a.mesh"
    f.write_bytes(_mesh(version, triangles=2))
    assert mesh.read(f) == (version, 1, 3, 2, 0, ((-5.0, 0.0, -3.0), (5.0, 9.0, 2.0)))


def test_read_refuses_what_is_not_whole(tmp_path):
    f = tmp_path / "a.mesh"
    good = _mesh()
    for data in (b"", b"nonsense" * 9, good + b"x", *(good[:n] for n in range(len(good)))):
        f.write_bytes(data)
        with pytest.raises(PrefabError, match="not a whole"):
            mesh.read(f)
    good = _mesh(signs=2)
    f.write_bytes(good)
    assert mesh.read(f).signs == 2
    f.write_bytes(good.replace(b"\x04mine", b"\x81\x01" + b"n" * 129))              # a long name's length takes two bytes
    assert mesh.read(f).signs == 2
    for n in range(len(_mesh()), len(good)):                     # the disk filled up while it wrote the signs
        f.write_bytes(good[:n])
        with pytest.raises(PrefabError, match="not a whole"):
            mesh.read(f)


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    try:
        c = config.load()
        from sdtdkit.poi.analyze import _game, _gamedata
        _game(c)
        monkeypatch.setitem(c.paths, "work_dir", str(tmp_path / "work"))
        monkeypatch.setitem(c.paths, "cache_dir", str(tmp_path / "cache"))
        monkeypatch.setattr(config, "load", lambda: c)
        monkeypatch.setenv("SDTDKIT_MODS", "")
        token = MODS.set("")
        _gamedata(c)
    except Exception as e:                       # no install on this machine
        pytest.skip(f"no game install configured: {e}")
    assert agentclient.home(c).is_relative_to(tmp_path)          # never the real agent client
    yield c
    MODS.reset(token)


class Game:
    """The agent client in the Prefab Editor, as far as `poi mesh` can tell."""

    def __init__(self, cfg, monkeypatch, running=False):
        self.cfg, self.running, self.log = cfg, running, []
        self.signs, self.broken, self.installed = iter(()), set(), None
        self.unknown, self.loads, self.writes, self.building = set(), True, _mesh(), False
        self.loaded, self.folder = None, None
        monkeypatch.setattr(agentclient, "running", lambda c: self.running)
        monkeypatch.setattr(agentclient, "prefab_editor", self.start)
        monkeypatch.setattr(agentclient, "stop", self.stop)
        monkeypatch.setattr(mods, "client_running", lambda: [])
        monkeypatch.setattr(bridge, "call", self.call)
        monkeypatch.setattr(mesh.time, "sleep", lambda s: None)

    def start(self, cfg):
        self.log.append("start")
        self.mods = sorted(p.name for p in (agentclient.data_dir(cfg) / "Mods").iterdir())
        self.running = True

    def stop(self, cfg):
        self.log.append("stop")
        self.running = False

    def call(self, cfg, target, method, params=None, timeout=30):
        assert target == "agent"
        path = (params or {}).get("path")
        if method == "console":
            name = params["command"].removeprefix("prefab load ").strip('"')
            self.log.append(f"load {name}")
            found = list((agentclient.data_dir(cfg) / "LocalPrefabs").rglob(f"{name}.tts"))
            assert len(found) == 1
            self.loaded = found[0] if self.loads else None
            self.stage = found[0].parent
            self.staged = sorted(f.name for f in found[0].parent.iterdir())
            return []
        if path == "PrefabEditModeManager.Instance.LoadedPrefab.Folder":
            return {"value": self.folder or (f"Z:{self.loaded.parent}" if self.loaded else None)}
        if path == "Block.GetBlockByName":
            return {"result": None if params["args"][0] in self.unknown else {"_type": "Block"}}
        if path == "ModManager.GetMod":
            name = {"TestMod": "test-mod", "ItemsOnly": "items-only"}[params["args"][0]]
            folder = agentclient.data_dir(cfg) / "Mods" / name
            if params["args"][0] in self.broken or not folder.is_dir():
                folder = self.installed
            return {"result": folder and {"_type": "Mod", "Path": agentclient.game_path(cfg, folder).replace("/", "\\")}}
        if path == "PrefabHelpers.CollectImposterSignData":
            self.log.append("signs")
            n = next(self.signs, 0)
            if n > 50:                                           # Inspect.Dump
                return {"result": {"_count": n, "first_50": ["ImposterCanvas"] * 50}}
            return {"result": ["ImposterCanvas"] * n if n else None}
        if path == "PrefabHelpers.convert":
            self.log.append("convert")
            self.building = True
            self.loaded.write_bytes(b"simplified")           # what a save in the editor would do to the prefab
            if self.writes is not None:
                self.loaded.with_suffix(".mesh").write_bytes(self.writes)
            return {"result": None}
        if path == "PrefabHelpers.Cleanup":
            self.log.append("cleanup")
            self.building = False
            return {"result": None}
        raise AssertionError((method, params))


def _copy(cfg, folder, name=SMALL, to=None):
    from sdtdkit.poi.analyze import find
    src = find(cfg, name)
    folder.mkdir(parents=True, exist_ok=True)
    for f in src.parent.glob(f"{name}.*"):
        if f.suffix != ".mesh":
            shutil.copyfile(f, folder / f"{to or name}{f.name[len(name):]}")
    return folder / (to or name)


def test_make(cfg, tmp_path, monkeypatch):
    game = Game(cfg, monkeypatch)
    base = _copy(cfg, tmp_path / "pois", to="mine_01")
    before = {f.name: f.read_bytes() for f in base.parent.iterdir()}
    base.with_name("mine_01.mesh").write_bytes(b"old")
    res = mesh.make(cfg, [str(base)])
    assert res["ok"] and game.log == ["start", "load mine_01", "convert", "cleanup", "stop"]        # no signs to wait for
    made = res["meshes"][0]
    assert made["replaced"] and made["triangles"] == 1 and Path(made["mesh"]) == base.with_name("mine_01.mesh")
    after = {f.name: f.read_bytes() for f in base.parent.iterdir()}
    assert after.pop("mine_01.mesh") == _mesh() and after == before              # nothing else changed, or left behind
    assert "mine_01.mesh" not in game.staged and "mine_01.blocks.nim" in game.staged
    assert not list((agentclient.data_dir(cfg) / "LocalPrefabs").iterdir())


def test_make_a_folder(cfg, tmp_path, monkeypatch):
    game = Game(cfg, monkeypatch)
    _copy(cfg, tmp_path / "pois", to="a_01")
    _copy(cfg, tmp_path / "pois/more", to="b_01")
    res = mesh.make(cfg, [str(tmp_path / "pois")], out=str(tmp_path / "out"))
    assert [m["prefab"] for m in res["meshes"]] == ["a_01", "b_01"]
    assert sorted(f.name for f in (tmp_path / "out").iterdir()) == ["a_01.mesh", "b_01.mesh"]
    assert game.log.count("start") == game.log.count("stop") == 1


def test_signs_are_waited_for(cfg, tmp_path, monkeypatch):
    """The game sets signs up after the prefab loads, and leaves out of the mesh those that aren't there yet."""
    game = Game(cfg, monkeypatch)
    clock = iter(range(10_000))
    monkeypatch.setattr(mesh.time, "monotonic", lambda: next(clock) / 10)
    base = _copy(cfg, tmp_path / "pois", "fastfood_02")
    assert mesh._sign_blocks(cfg, base) == 5
    game.signs = iter([0, 0, 2, 3, 5, 9])
    res = mesh.make(cfg, [str(base)])
    assert game.log.count("signs") == 5 and game.log.index("convert") > game.log.index("signs")      # all there: go on
    assert res["meshes"][0]["sign_blocks"] == 5
    game.log.clear()
    game.signs = iter([0, 4, *[4] * 1000])                                       # one is not for distant meshes
    assert mesh.make(cfg, [str(base)])["ok"]
    assert 10 < game.log.count("signs") < 200
    game.log.clear()
    monkeypatch.setattr(mesh, "_sign_blocks", lambda c, b: 90)
    game.signs = iter([n for n in range(48, 91) for _ in range(9)])              # slow, but always another one
    assert mesh.make(cfg, [str(base)])["ok"] and game.log.count("signs") == 42 * 9 + 1


def test_failures_clean_up(cfg, tmp_path, monkeypatch):
    game = Game(cfg, monkeypatch)
    base = _copy(cfg, tmp_path / "pois", to="mine_01")
    target = base.with_name("mine_01.mesh")
    target.write_bytes(b"old")
    game.loads = False
    res = mesh.make(cfg, [str(base)])
    assert not res["ok"] and "could not load" in res["meshes"][0]["error"]
    game.loads, game.writes = True, _mesh(triangles=0)
    assert "empty" in mesh.make(cfg, [str(base)])["meshes"][0]["error"]
    game.folder = "Z:/work/LocalPrefabs/someone"                                 # the game searches links the kit doesn't
    assert "another prefab by this name" in mesh.make(cfg, [str(base)])["meshes"][0]["error"]
    assert game.log[-2:] == ["load mine_01", "stop"]                             # so it never wrote there
    game.folder = None
    game.writes = _mesh()[:-3]
    with pytest.raises(PrefabError, match="not a whole"):
        mesh.make(cfg, [str(base)])
    game.writes = None
    with pytest.raises(PrefabError, match="did not finish"):
        mesh.make(cfg, [str(base)], timeout=0.05)
    assert not game.running and not game.building and game.log.count("stop") == 5
    assert target.read_bytes() == b"old"                                         # only a good mesh replaces it
    assert not list((agentclient.data_dir(cfg) / "LocalPrefabs").iterdir())


def test_other_files_are_left_alone(cfg, tmp_path, monkeypatch):
    game = Game(cfg, monkeypatch)
    base = _copy(cfg, tmp_path / "pois", to="mine_01")
    local = agentclient.data_dir(cfg) / "LocalPrefabs"
    keep = [local / mesh.STAGE / "work.tts", local / f"{mesh.STAGE}old/work.tts", base.with_name("mine_01.mesh.tmp"),
            base.with_name("mine_01.mesh.7dtd-kit-new")]
    for f in keep:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("mine")
    out = local / "out"                                                          # an odd place, but theirs to choose
    assert mesh.make(cfg, [str(base)], out=str(out))["ok"] and (out / "mine_01.mesh").read_bytes() == _mesh()
    assert mesh.make(cfg, [str(base)])["ok"]
    monkeypatch.setattr(agentclient, "prefab_editor", lambda c: (_ for _ in ()).throw(agentclient.ClientError("in a world")))
    with pytest.raises(agentclient.ClientError, match="in a world"):
        mesh.make(cfg, [str(base)])
    assert all(f.read_text() == "mine" for f in keep) and not game.stage.exists()
    assert base.with_name("mine_01.mesh").stat().st_mode == base.with_name("mine_01.tts").stat().st_mode


def test_the_games_prefabs_behind_links(cfg, tmp_path, monkeypatch):
    game = Game(cfg, monkeypatch)
    real = tmp_path / "other-drive/Prefabs"
    _copy(cfg, real / "POIs", to="shipped_01")
    install = tmp_path / "install"
    (install / "Data").mkdir(parents=True)
    (install / "Data/Prefabs").symlink_to(real)
    monkeypatch.setitem(cfg.paths, "server_dir", str(install))
    for path in (install / "Data/Prefabs/POIs/shipped_01", real / "POIs/shipped_01"):
        with pytest.raises(PrefabError, match="the game's own"):
            mesh.make(cfg, [str(path)])
    assert game.log == []


def test_refusals(cfg, tmp_path, monkeypatch):
    game = Game(cfg, monkeypatch)
    with pytest.raises(PrefabError, match="the game's own"):
        mesh.make(cfg, [SMALL])
    with pytest.raises(PrefabError, match="the game's own"):
        mesh.make(cfg, [SMALL], out=str(Path(cfg.paths["client_dir"]) / "Data/Prefabs/POIs"))
    a, b = _copy(cfg, tmp_path / "a", to="same_01"), _copy(cfg, tmp_path / "b", to="Same_01")
    with pytest.raises(PrefabError, match="Two prefabs"):
        mesh.make(cfg, [str(a), str(b)])
    monkeypatch.setattr(mods, "client_running", lambda: [{"pid": 1}])
    with pytest.raises(agentclient.ClientError, match="own game is running"):
        mesh.make(cfg, [str(b)], out=str(tmp_path / "out"))
    game.running = True
    with pytest.raises(agentclient.ClientError, match="agent client is running"):
        mesh.make(cfg, [str(b)], out=str(tmp_path / "out"))
    assert game.log == []                                                        # none of them started the game


def test_mod_blocks(cfg, tmp_path, monkeypatch):
    """A prefab with a mod's blocks takes that mod into the agent client for as long as it runs."""
    from sdtdkit.poi.analyze import use_mod_of
    mod = tmp_path / "test-mod"
    (mod / "Config").mkdir(parents=True)
    (mod / "Config/blocks.xml").write_text('<configs><append xpath="/blocks"><block name="testMeshCube">'
                                           '<property name="Extends" value="concreteShapes:cube"/></block></append></configs>')
    (mod / "ModInfo.xml").write_text('<xml><Name value="TestMod"/><DisplayName value="Test"/></xml>')
    base = _copy(cfg, mod / "Prefabs/POIs", to="modded_01")
    nim = base.with_name("modded_01.blocks.nim")
    from sdtdkit.poi.scripts.tts import Prefab, read_nim
    _, names = read_nim(str(nim))
    used = {int(i) for i in set((Prefab(f"{base}.tts").blocks & 0xFFFF).reshape(-1).tolist())}
    old = next(n for i, n in names.items() if i in used and i and nim.read_bytes().count(bytes([len(n)]) + n.encode()) == 1)
    nim.write_bytes(nim.read_bytes().replace(bytes([len(old)]) + old.encode(), b"\x0ctestMeshCube"))
    use_mod_of(base)
    assert "testMeshCube" in mesh._blocks([base]) and len(mesh._blocks([base])) > 3

    game = Game(cfg, monkeypatch)
    folder = agentclient.data_dir(cfg) / "Mods"
    assert mesh.make(cfg, [str(base)])["ok"]
    assert game.mods == ["test-mod"] and not list(folder.iterdir())
    vanilla = next(n for n in mesh._blocks([base]) if n != "testMeshCube")
    for name in ("testMeshCube", vanilla):                       # a mod can take out one of the game's own too
        game.unknown = {name}
        with pytest.raises(agentclient.ClientError, match=f"{name}.*mod load-check"):
            mesh.make(cfg, [str(base)])
    game.unknown = set()
    game.broken = {"TestMod"}                                    # its DLL doesn't fit this game version, say
    with pytest.raises(agentclient.ClientError, match="did not load test-mod"):
        mesh.make(cfg, [str(base)])
    game.installed = tmp_path / "game/Mods/test-mod"             # and the game takes the older one the player has installed
    with pytest.raises(agentclient.ClientError, match="did not load test-mod"):
        mesh.make(cfg, [str(base)])
    game.broken = set()
    assert mesh.make(cfg, [str(base)])["ok"]

    # a prefab of the installed copy: loaded where it is, in its place in the load order, not copied
    shutil.copytree(mod, game.installed)
    monkeypatch.setattr(mods, "client_mods_dir", lambda c: tmp_path / "game/Mods")
    assert mesh.make(cfg, [str(game.installed / "Prefabs/POIs/modded_01")], out=str(tmp_path / "out"))["ok"] and game.mods == []
    game.installed = None
    monkeypatch.setattr(mods, "client_mods_dir", lambda c: tmp_path / "none")

    # a mod that only changes the game's own blocks alters the mesh too
    plain = _copy(cfg, tmp_path / "pois", to="plain_01")
    game.log.clear()
    with pytest.raises(PrefabError, match="different mods.*modded_01 test-mod; plain_01 none"):
        mesh.make(cfg, [str(base), str(plain)])                  # the mod would show in the other one's mesh
    assert game.log == []
    monkeypatch.setenv("SDTDKIT_MODS", str(mod))
    assert mesh.make(cfg, [str(plain)])["ok"] and game.mods == ["test-mod"]
    monkeypatch.setenv("SDTDKIT_MODS", "")
    assert mesh.make(cfg, [str(plain)])["ok"] and game.mods == []

    # one named in SDTDKIT_MODS counts whatever it holds: another mod's patch can ask whether it's loaded
    items = tmp_path / "items-only"
    (items / "Config").mkdir(parents=True)
    (items / "Config/items.xml").write_text("<configs/>")
    (items / "ModInfo.xml").write_text('<xml><Name value="ItemsOnly"/><DisplayName value="Items"/></xml>')
    monkeypatch.setenv("SDTDKIT_MODS", str(items))
    assert mesh.make(cfg, [str(base)])["ok"] and game.mods == ["items-only", "test-mod"]
    monkeypatch.setenv("SDTDKIT_MODS", "")

    # a block only the game knows, from a mod installed there, may be a sign
    alone = _copy(cfg, tmp_path / "pois", to="alone_01")
    shutil.copyfile(nim, alone.with_name("alone_01.blocks.nim"))
    use_mod_of(alone)
    assert mesh._sign_blocks(cfg, alone) > 0
    use_mod_of(base)
    assert mesh._sign_blocks(cfg, base) == 0

    # a copy that is there already, by folder or by Name, may be another version: not replaced, not drawn with
    for name in ("test-mod", "elsewhere"):
        shutil.copytree(mod, folder / name, dirs_exist_ok=True)
        (folder / name / "old.txt").write_text("1.0")
        game.log.clear()
        with pytest.raises(agentclient.ClientError, match="own copy of test-mod"):
            mesh.make(cfg, [str(base)])
        assert (folder / name / "old.txt").read_text() == "1.0" and "start" not in game.log
        (folder / name).rename(tmp_path / f"was-{name}")

    def full(cfg, src, folder, force=False):                     # the disk fills up half way
        (folder / f"{src.name}.7dtd-kit-new").mkdir()
        raise OSError("No space left on device")
    monkeypatch.setattr(mods, "deploy", full)
    before = sorted(p.name for p in agentclient.home(cfg).iterdir())
    with pytest.raises(OSError):
        mesh.make(cfg, [str(base)])
    assert not list(folder.iterdir()) and sorted(p.name for p in agentclient.home(cfg).iterdir()) == before


def test_lint_flags_a_stale_mesh(cfg, tmp_path):
    base = _copy(cfg, tmp_path / "pois", to="mine_01")
    tts, m = base.with_name("mine_01.tts"), base.with_name("mine_01.mesh")

    def warnings():
        return [w for w in lint(cfg, str(base))["warnings"] if ".mesh" in w]
    assert len(warnings()) == 1 and "poi mesh" in warnings()[0]                  # none at all
    m.write_bytes(_mesh())
    os.utime(tts, (1000, 1000))
    os.utime(m, (990, 990))                                                      # copied together, in some order
    assert warnings() == []
    os.utime(tts, (9000, 9000))
    assert len(warnings()) == 1 and "older than" in warnings()[0]


@pytest.mark.parametrize("states, accepted, outcome", [
    ([{"open_windows": ["windowEula"]}, {"open_windows": ["windowEula"]}, {"main_menu_ready": True}], True, "menu"),
    ([{"open_windows": ["windowEula"]}], False, "EULA"),
    ([{"main_menu_ready": True}], False, "EULA"),                # they declined it
    ([{"in_world": True}], True, "menu"),
])
def test_main_menu_waits_out_an_accepted_eula(monkeypatch, states, accepted, outcome):
    left = iter(states)

    def call(cfg, target, method, params=None, timeout=30):
        return next(left) if method == "client_state" else {"result": accepted}
    monkeypatch.setattr(bridge, "call", call)
    monkeypatch.setattr(agentclient.time, "sleep", lambda s: None)
    if outcome == "menu":
        assert agentclient._main_menu(None) == states[-1]
    else:
        with pytest.raises(agentclient.ClientError, match="EULA"):
            agentclient._main_menu(None)


def test_prefab_editor_waits_until_it_is_ready(monkeypatch):
    """The editor opens a prefab of its own a second after it starts, which would replace one loaded before that."""
    states = iter([{"main_menu_ready": True}, {}, {"in_world": True, "open_windows": ["loadingScreen"]}] + [{"in_world": True}] * 9)
    voxel = iter([None, None, "Prefab"])
    log, prefs, started = [], {}, []

    def call(cfg, target, method, params=None, timeout=30):
        log.append(params.get("command") or params["path"] if params else method)
        if method == "client_state":
            return next(states)
        if params["path"] == "GamePrefs.Set":
            prefs.__setitem__(*params["args"])
        if params["path"].startswith("GamePrefs.Get"):
            return {"result": prefs[params["args"][0]]}
        if params["path"].endswith("StartServers"):
            started.append(params["args"])
        return {"result": True, "value": next(voxel) if method == "inspect" else None}
    monkeypatch.setattr(agentclient, "launch", lambda c: log.append("launch"))
    monkeypatch.setattr(agentclient.time, "sleep", lambda s: None)
    monkeypatch.setattr(bridge, "call", call)
    agentclient.prefab_editor(None)
    assert log[0] == "launch" and next(voxel, "used up") == "used up"
    assert started == [["", True]]                               # offline: no lobby on the player's Steam account
    assert prefs["GameWorld"] == "Empty" and prefs["GameMode"] == "GameModeEditWorld"


@pytest.mark.skipif(os.name == "nt", reason="Windows has no SIGTERM to catch")
def test_a_terminated_command_cleans_up(tmp_path):
    """A job runner's timeout ends the command with SIGTERM, which would leave the game and the mod copies behind."""
    log = tmp_path / "log"
    code = f"""
import time
from pathlib import Path
from sdtdkit import cli, config
from sdtdkit.poi import mesh
config.load = lambda: None
def make(*a, **k):
    try:
        Path({str(log)!r}).write_text("working")
        time.sleep(30)
    finally:
        Path({str(log)!r}).write_text("cleaned up")
mesh.make = make
cli.main(["poi", "mesh", "x"])
"""
    p = subprocess.Popen([sys.executable, "-c", code])
    while not (log.is_file() and log.read_text()):
        assert p.poll() is None
        time.sleep(0.02)
    p.terminate()
    assert p.wait(10) == 143 and log.read_text() == "cleaned up"


@pytest.mark.skipif(os.name == "nt", reason="uses sleep and SIGTERM")
def test_stop_leaves_no_game_behind_when_interrupted(cfg, monkeypatch):
    """The kit is told to stop while it waits for the game to quit."""
    game = subprocess.Popen(["sleep", "60"])
    agentclient._save_state(cfg, {"pid": game.pid})

    def interrupted(*a, **k):
        raise SystemExit(143)
    monkeypatch.setattr(bridge, "call", interrupted)
    with pytest.raises(SystemExit):
        agentclient.stop(cfg)
    assert not psutil.pid_exists(game.pid) and agentclient._state(cfg)["pid"] is None


def test_the_mcp_tool_runs_the_command(monkeypatch):
    """In a process of its own, which cleans up when the MCP host closes."""
    import json
    from sdtdkit import mcp_server, poi
    tools = {}
    monkeypatch.setattr(mcp_server, "tool", lambda f: tools.setdefault(f.__name__, f))
    poi._register()
    ran = []

    def run(cmd, **k):
        ran.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(answer), "")
    monkeypatch.setattr(poi.subprocess, "run", run)
    answer = {"ok": True, "meshes": []}
    assert tools["poi_mesh"](["a_01", "b_01"], "/tmp/out") == answer
    assert ran[0][1:] == ["-m", "sdtdkit.cli", "poi", "mesh", "--out", "/tmp/out", "--", "a_01", "b_01"]
    answer = {"error": "ClientError", "message": "The agent client is running"}
    with pytest.raises(PrefabError, match="is running"):
        tools["poi_mesh"](["a_01"])
    monkeypatch.undo()
    p = subprocess.run([sys.executable, *ran[0][1:-2], "no_such_prefab_x"], capture_output=True, text=True)
    assert p.returncode and "message" in json.loads(p.stdout)                    # the real command takes these arguments
