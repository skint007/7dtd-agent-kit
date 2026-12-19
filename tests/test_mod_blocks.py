"""Blocks a mod adds: the POI scripts' GameData reads them from SDTDKIT_MODS, and a prefab inside a mod folder brings
that mod's blocks into every check and render, for that call only. Needs a configured game install (vanilla block definitions); skipped
without one."""

import os
import sys
import threading
from pathlib import Path

import pytest

from sdtdkit import config

MOD_BLOCKS = """<configs>
  <append xpath="/blocks">
    <block name="testPropMaster">
      <property name="CreativeMode" value="None"/>
      <property name="Shape" value="ModelEntity"/>
      <property name="Model" value="@:Entities/Misc/block_missingPrefab.prefab"/>
      <property name="Place" value="TowardsPlacerInverted"/>
    </block>
    <block name="testPropSlot">
      <property name="Extends" value="testPropMaster"/>
      <property name="Model" value="#@modfolder:Resources/TestProps.unity3d?testSlot"/>
      <property name="MultiBlockDim" value="1,2,1"/>
    </block>
    <block name="cntToilet03">
      <property name="Extends" value="testPropMaster"/>
    </block>
  </append>
</configs>
"""


@pytest.fixture()
def mod(tmp_path, monkeypatch):
    try:
        cfg = config.load()
        from sdtdkit.poi.analyze import _game, _gamedata
        _game(cfg)
        _gamedata(cfg)            # sets SEVEN_DAYS_TO_DIE for the scripts
    except Exception as e:        # no install on this machine
        pytest.skip(f"no game install configured: {e}")
    from sdtdkit.poi import scripts
    sys.path.insert(0, str(Path(scripts.__file__).parent))
    folder = tmp_path / "test-mod"
    (folder / "Config").mkdir(parents=True)
    (folder / "Config" / "blocks.xml").write_text(MOD_BLOCKS)
    (folder / "ModInfo.xml").write_text('<xml><Name value="TestMod"/></xml>')
    monkeypatch.setenv("SDTDKIT_MODS", "")
    from sdtdkit.poi.analyze import MODS
    token = MODS.set(None)        # find() keeps a prefab's mod for the rest of the call (here: this thread's context)
    yield cfg, folder
    MODS.reset(token)


def test_mod_blocks_known_only_with_the_mod(mod):
    _, folder = mod
    from gamedata import GameData
    assert not GameData().exists("testPropSlot")
    g = GameData(mods=[str(folder)])
    assert g.exists("testPropSlot")
    assert g.multidim("testPropSlot") == (1, 2, 1)
    assert g.props("testPropSlot")["Place"] == "TowardsPlacerInverted"           # inherited from its master
    assert g.mod_model("testPropSlot") == (str(folder / "Resources/TestProps.unity3d"), "testSlot")
    assert g.mod_model("testPropMaster") is None                                # a vanilla model path
    assert g.mod_of.get("cntToilet03") is None, "a mod block may not replace a vanilla one of the same name"


def test_mod_blocks_from_env(mod, monkeypatch):
    _, folder = mod
    from gamedata import GameData
    monkeypatch.setenv("SDTDKIT_MODS", os.pathsep.join([str(folder), "/no/such/mod"]))
    assert GameData().exists("testPropSlot")


def test_prefab_in_a_mod_brings_its_blocks(mod, monkeypatch):
    cfg, folder = mod
    from sdtdkit.poi.analyze import _gamedata, active_mods, find
    pois = folder / "Prefabs" / "POIs"
    pois.mkdir(parents=True)
    (pois / "test_poi.tts").write_bytes(b"")
    assert find(cfg, str(pois / "test_poi")) == pois / "test_poi"
    assert str(folder) in active_mods().split(os.pathsep)
    assert os.environ["SDTDKIT_MODS"] == ""                             # the user's own setting is left alone
    assert _gamedata(cfg).exists("testPropSlot")


def test_mod_blocks_review_round_one(mod, tmp_path):
    cfg, folder = mod
    from gamedata import GameData
    import fronts
    from sdtdkit.poi.analyze import active_mods, find, lint
    # blocks in a file the patch includes; a child of another mod's block draws from that mod's bundle
    (folder / "Config" / "blocks.xml").write_text(MOD_BLOCKS.replace("</configs>", '<include filename="more.xml"/></configs>'))
    (folder / "Config" / "more.xml").write_text('<configs><append xpath="/blocks"><block name="testPropMore">'
                                                '<property name="Model" value="#@modfolder:/Resources/More.unity3d?'
                                                'assets/more/testMore.prefab"/></block></append></configs>')
    addon = tmp_path / "addon"
    (addon / "Config").mkdir(parents=True)
    (addon / "Config" / "blocks.xml").write_text('<configs><append xpath="/blocks"><block name="testPropChild">'
                                                 '<property name="Extends" value="testPropSlot"/></block></append></configs>')
    g = GameData(mods=[str(folder), str(addon)])
    assert g.mod_model("testPropMore") == (str(folder / "Resources/More.unity3d"), "testMore")
    assert g.mod_model("testPropChild") == (str(folder / "Resources/TestProps.unity3d"), "testSlot")
    # a prefab outside any mod, opened after one inside it, doesn't keep the mod; `..` in the path doesn't count
    pois = folder / "Prefabs" / "POIs"
    pois.mkdir(parents=True)
    (pois / "test_poi.tts").write_bytes(b"")
    (tmp_path / "plain.tts").write_bytes(b"")
    assert fronts.info("testPropSlot") is None                          # vanilla only, so far
    find(cfg, str(pois / "test_poi"))
    assert fronts.info("testPropSlot")["front"] == "north"              # fronts reads the mod in use
    find(cfg, str(folder / ".." / "plain"))
    assert active_mods() == ""
    lint(cfg, str(folder))                                               # linting the mod folder brings its blocks
    assert str(folder) in active_mods().split(os.pathsep)


def test_mod_blocks_review_round_two(mod):
    cfg, folder = mod
    from sdtdkit.poi.analyze import _gamedata, find
    from sdtdkit.poi.facing import report
    pois = folder / "Prefabs" / "POIs"
    pois.mkdir(parents=True)
    (pois / "test_poi.tts").write_bytes(b"")
    find(cfg, str(pois / "test_poi"))
    assert report(cfg, "testPropSlot")["front"] == "north"                # from its Place, like fronts
    assert not _gamedata(cfg).exists("testPropMore")
    # a prop added to the mod while a long-running process has it open; an <Include> written in capitals
    (folder / "Config" / "more.xml").write_text('<configs><append xpath="/blocks"><block name="testPropMore"/>'
                                                '</append></configs>')
    (folder / "Config" / "blocks.xml").write_text(MOD_BLOCKS.replace("</configs>", '<Include filename="more.xml"/></configs>'))
    assert _gamedata(cfg).exists("testPropMore")


def test_concurrent_calls_keep_their_own_mods(mod, tmp_path):
    """Two MCP tool calls on prefabs from two mods that define one block name differently (#62). Each call's find()
    runs before either reads its blocks, so a shared mod list would hand both calls the second mod's block."""
    import anyio
    from sdtdkit import mcp_server
    from sdtdkit.poi.analyze import _gamedata, active_mods, find
    cfg, _ = mod
    prefabs = {}
    for name, place in (("modA", "TowardsPlacer"), ("modB", "TowardsPlacer90")):
        folder = tmp_path / name
        (folder / "Config").mkdir(parents=True)
        (folder / "Config" / "blocks.xml").write_text(f'<configs><append xpath="/blocks"><block name="testSame">'
                                                      f'<property name="Place" value="{place}"/></block></append></configs>')
        (folder / "ModInfo.xml").write_text(f'<xml><Name value="{name}"/></xml>')
        (folder / "Prefabs").mkdir()
        (folder / "Prefabs" / "poi.tts").write_bytes(b"")
        prefabs[name] = str(folder / "Prefabs" / "poi")
    both_found = threading.Barrier(2, timeout=30)

    def probe_mod_set(prefab: str = "") -> tuple:
        if not prefab:
            return active_mods(), _gamedata(cfg).props("testSame").get("Place")
        find(cfg, prefab)
        both_found.wait()
        import fronts
        return _gamedata(cfg).props("testSame")["Place"], fronts.info("testSame")["place"]

    call = mcp_server.tool(probe_mod_set)            # the MCP server's wrapper: a worker thread per call

    async def main():
        out = {}

        async def one(name):
            out[name] = await call(prefabs[name])
        async with anyio.create_task_group() as tg:
            for name in prefabs:
                tg.start_soon(one, name)
        out["after"] = await call()                   # a call starts from the user's list, not a leftover
        return out

    find(cfg, prefabs["modA"])                         # an earlier call in this context left modA behind
    out = anyio.run(main)
    assert out["modA"] == ("TowardsPlacer", "TowardsPlacer")
    assert out["modB"] == ("TowardsPlacer90", "TowardsPlacer90")
    assert out["after"] == ("", None)
