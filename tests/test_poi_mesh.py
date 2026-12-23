"""`poi mesh` (sdtdkit.poi.mesh): reading .mesh files, and building them with the agent client. The game is played by a
fake bridge here; needs a configured game install for the vanilla prefabs, skipped without one."""

import os
import shutil
import struct
from pathlib import Path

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
    return out + (struct.pack("<H", signs) + b"sign" * signs if version >= 7 else b"")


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
    f.write_bytes(_mesh(signs=2))
    assert mesh.read(f).signs == 2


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
        self.signs = iter(())
        self.unknown, self.loads, self.writes, self.building = set(), True, _mesh(), False
        self.loaded = None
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
            self.staged = sorted(f.name for f in found[0].parent.iterdir())
            return []
        if path == "PrefabEditModeManager.Instance.LoadedPrefab.Name":
            return {"value": self.loaded.stem if self.loaded else None}
        if path == "Block.GetBlockByName":
            return {"result": None if params["args"][0] in self.unknown else {"_type": "Block"}}
        if path == "PrefabHelpers.CollectImposterSignData":
            self.log.append("signs")
            n = next(self.signs, 0)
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


def test_make_a_folder_and_a_running_client(cfg, tmp_path, monkeypatch):
    game = Game(cfg, monkeypatch, running=True)
    _copy(cfg, tmp_path / "pois", to="a_01")
    _copy(cfg, tmp_path / "pois/more", to="b_01")
    res = mesh.make(cfg, [str(tmp_path / "pois")], out=str(tmp_path / "out"))
    assert [m["prefab"] for m in res["meshes"]] == ["a_01", "b_01"] and "client stop" in res["client"]
    assert sorted(f.name for f in (tmp_path / "out").iterdir()) == ["a_01.mesh", "b_01.mesh"]
    assert "stop" not in game.log                                                # someone else started it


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
    game.writes = _mesh()[:-3]
    with pytest.raises(PrefabError, match="not a whole"):
        mesh.make(cfg, [str(base)])
    game.writes = None
    with pytest.raises(PrefabError, match="did not finish"):
        mesh.make(cfg, [str(base)], timeout=0.05)
    assert not game.running and not game.building and game.log.count("stop") == 4
    assert target.read_bytes() == b"old"                                         # only a good mesh replaces it
    assert not list((agentclient.data_dir(cfg) / "LocalPrefabs").iterdir())


def test_refusals(cfg, tmp_path, monkeypatch):
    game = Game(cfg, monkeypatch)
    with pytest.raises(PrefabError, match="the game's own"):
        mesh.make(cfg, [SMALL])
    with pytest.raises(PrefabError, match="the game's own"):
        mesh.make(cfg, [SMALL], out=str(Path(cfg.paths["client_dir"]) / "Data/Prefabs/POIs"))
    a, b = _copy(cfg, tmp_path / "a", to="same_01"), _copy(cfg, tmp_path / "b", to="Same_01")
    with pytest.raises(PrefabError, match="Two prefabs"):
        mesh.make(cfg, [str(a), str(b)])
    left = _copy(cfg, agentclient.data_dir(cfg) / "LocalPrefabs", to="same_01")
    with pytest.raises(PrefabError, match="already has a prefab"):
        mesh.make(cfg, [str(a)])
    assert left.with_name("same_01.tts").is_file()                               # someone's: not ours to take away
    monkeypatch.setattr(mods, "client_running", lambda: [{"pid": 1}])
    with pytest.raises(agentclient.ClientError, match="own game is running"):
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
    assert set(mesh._mod_blocks(cfg, [base])) == {"testMeshCube"}

    game = Game(cfg, monkeypatch)
    folder = agentclient.data_dir(cfg) / "Mods"
    assert mesh.make(cfg, [str(base)])["ok"]
    assert game.mods == ["test-mod"] and not list(folder.iterdir())
    mods.deploy(cfg, mod, folder)                                                # there before: stays
    assert mesh.make(cfg, [str(base)])["ok"] and [p.name for p in folder.iterdir()] == ["test-mod"]

    game.unknown = {"testMeshCube"}
    with pytest.raises(agentclient.ClientError, match="testMeshCube.*mod load-check"):
        mesh.make(cfg, [str(base)])
    game.running = True
    with pytest.raises(agentclient.ClientError, match="already running without their mod"):
        mesh.make(cfg, [str(base)])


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


def test_prefab_editor_leaves_a_world_alone(monkeypatch):
    monkeypatch.setattr(agentclient, "running", lambda c: True)
    monkeypatch.setattr(agentclient, "_bridge_ready", lambda c: True)
    monkeypatch.setattr(bridge, "call", lambda c, t, method, params=None, timeout=30:
                        {"in_world": True} if method == "client_state" else {"result": False})
    with pytest.raises(agentclient.ClientError, match="in a world"):
        agentclient.prefab_editor(None)
