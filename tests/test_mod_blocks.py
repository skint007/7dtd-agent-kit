"""Blocks a mod adds: the POI scripts' GameData reads them from SDTDKIT_MODS, and a prefab inside a mod folder brings
that mod's blocks into every check and render. Needs a configured game install (vanilla block definitions); skipped
without one."""

import os
import sys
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
    return cfg, folder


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
    from sdtdkit.poi.analyze import _gamedata, find
    pois = folder / "Prefabs" / "POIs"
    pois.mkdir(parents=True)
    (pois / "test_poi.tts").write_bytes(b"")
    assert find(cfg, str(pois / "test_poi")) == pois / "test_poi"
    assert str(folder) in os.environ["SDTDKIT_MODS"].split(os.pathsep)
    assert _gamedata(cfg).exists("testPropSlot")
