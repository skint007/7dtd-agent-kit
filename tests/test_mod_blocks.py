"""Mods' config: the POI scripts' GameData applies the patches of the mods in SDTDKIT_MODS as the game does, and a prefab
inside a mod folder brings that mod's blocks into every check and render, for that call only. Needs a configured game install (vanilla block definitions); skipped
without one."""

import importlib
import os
import shutil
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
        monkeypatch.setitem(cfg.paths, "cache_dir", str(tmp_path / "cache"))   # mods' patched config goes here
        monkeypatch.setattr(config, "load", lambda: cfg)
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
    (folder / "ModInfo.xml").write_text('<xml><Name value="TestMod"/><DisplayName value="Test"/></xml>')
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
    # a block defined again replaces the earlier one, as in game (Block.Init: "overriding with latest definition")
    assert g.blocks["cntToilet03"].find("property[@name='Extends']").get("value") == "testPropMaster"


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
    addon = tmp_path / "test-mod-addon"         # loads after test-mod (folder order): its block extends one there
    (addon / "Config").mkdir(parents=True)
    (addon / "Config" / "blocks.xml").write_text('<configs><append xpath="/blocks"><block name="testPropChild">'
                                                 '<property name="Extends" value="testPropSlot"/></block></append></configs>')
    (addon / "ModInfo.xml").write_text('<xml><Name value="TestAddon"/><DisplayName value="Addon"/></xml>')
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


def test_mod_config_patches_apply_as_in_game(mod, tmp_path):
    """A mod's patches to existing blocks and paints, and only the conditional branch the game takes (#61, #46)."""
    cfg, folder = mod
    from gamedata import GameData
    (folder / "Config" / "blocks.xml").write_text("""<configs>
  <set xpath="/blocks/block[@name='concreteShapes']/property[@name='Texture']/@value">7</set>
  <conditional>
    <if cond="mod_loaded('TestAddon') and game_loaded()"><append xpath="/blocks"><block name="testCabinet">
      <property name="Model" value="HD"/></block></append></if>
    <else><append xpath="/blocks"><block name="testCabinet"><property name="Model" value="SD"/></block></append></else>
  </conditional>
  <insertAfter xpath="/blocks/block[@name='noSuchBlock']"><block name="testOrphan"/></insertAfter>
  <append xpath="/blocks"><block name="testTrimShapes" shapes="trim"/><block name="testWideShapes" shapes="testWide"/>
    <block name="testVariantChild"><property name="Extends" value="concreteShapes:cube" param1="AutoShape"/></block>
    <block name="testShapeChild"><property name="Extends" value="concreteShapes:cube"/></block></append>
  <insertBefore xpath="/blocks/block[1]"><block name="testWideBase"><property name="MultiBlockDim" value="2,1,1"/></block>
  </insertBefore>
</configs>""")
    (folder / "Config" / "shapes.xml").write_text("""<configs>
  <setattribute xpath="/shapes/shape[@name='cubeQuarterCornerInsideTrim']" name="tag">Trim</setattribute>
  <append xpath="/shapes"><shape name="testWideCube" tag="testWide"><property name="Extends" value="testWideBase"/></shape>
  </append>
</configs>""")
    (folder / "Config" / "painting.xml").write_text('<configs><append xpath="/paints"><paint id="250" name="x">'
                                                     '<property name="TextureId" value="7"/></paint></append></configs>')
    addon = tmp_path / "addon2"
    addon.mkdir()
    (addon / "ModInfo.xml").write_text('<xml><Name value="TestAddon"/></xml>')
    assert GameData(mods=[str(folder), str(addon)]).props("testCabinet")["Model"] == "SD"   # no DisplayName: skipped (#103)
    (addon / "ModInfo.xml").write_text('<xml><Name value="TestAddon"/><DisplayName value="Addon"/></xml>')
    g = GameData(mods=[str(folder)])
    assert g.props("concreteShapes:cube")["Texture"] == "7"
    assert g.paint_texture[250] == 7
    assert g.props("testCabinet")["Model"] == "SD"
    assert not g.exists("testOrphan")
    # the game makes a variant only for the shapes a family's shapes= allows, tag matched ignoring case (#79)
    assert g.exists("testTrimShapes:cubeQuarterCornerInsideTrim") and g.exists("testTrimShapes:VariantHelper")
    assert not g.exists("testTrimShapes:cube") and not g.exists("testTrimShapes")
    assert not g.exists("bulletproofShapes:cube") and g.exists("concreteShapes:cube")
    # a shape's Extends names a block the variant is built from: a wrong size lets Builder overlap the other half (#84)
    assert g.multidim("testWideShapes:testWideCube") == g.multidim("testWideShapes:VariantHelper") == (2, 1, 1)
    assert GameData(mods=[str(folder), str(addon)]).props("testCabinet")["Model"] == "HD"   # game_loaded(): can't tell
    # the game stops reading blocks.xml, and every block after goes missing in game (#87): at a block named without a
    # ':' that inherits a variant's AutoShape; earlier, at the first vanilla shapes="All" family, when a shape's base
    # is appended after it. xml-check must say so, and take a family:shape Extends
    assert g.blocks_stop().element.get("name") == "testShapeChild"
    from sdtdkit.xmlcheck import check_mod
    blocks = folder / "Config" / "blocks.xml"
    blocks.write_text(blocks.read_text().replace('<insertBefore xpath="/blocks/block[1]">', '<append xpath="/blocks">')
                      .replace("</insertBefore>", "</append>"))
    [error] = [e for e in check_mod(cfg, folder)["errors"] if e.startswith("blocks.xml:")]
    assert '<block name="woodShapes">' in error and "Could not find Extends block testWideBase" in error
    # and at a composite block with no features (#124). They're inherited unless the Extends leaves them out
    (folder / "Config" / "shapes.xml").unlink()
    composite = ('<configs><append xpath="/blocks"><block name="testMaster"><property name="Extends" '
                 'value="cntFridgeStainlessSteel"{}/><property name="Class" value="CompositeTileEntity"/></block></append></configs>')
    for skip, thrown in (("", None), (' param1="CompositeFeatures"', "has no CompositeFeatures property"),
                         (' param1="CompositeFeatures.TEFeatureStorage"', "No CompositeFeatures specified!")):
        blocks.write_text(composite.format(skip))
        errors = [e for e in check_mod(cfg, folder)["errors"] if e.startswith("blocks.xml:")]
        assert not errors if thrown is None else '<block name="testMaster">' in errors[0] and thrown in errors[0]
    # a conditional the kit can't tell offline: a stop only one way is a warning, one both ways an error (#128)
    good, bad = (composite.format(p).removeprefix("<configs>").removesuffix("</configs>")
                 for p in ("", ' param1="CompositeFeatures"'))
    drop = """<remove xpath="/blocks/block[@name='testMaster']/property[@name='Extends']"/>"""
    typo = '<append xpath="/blocks"><block name="testTypo"><property name="Extends" value="noSuchBlock"/></block></append>'
    when = """<conditional><if cond="gamepref('GameDifficulty') == 0">{}</if><else>{}</else></conditional>"""
    for patch, level in ((good + when.format(drop, ""), "warnings"), (when.format("", bad), "warnings"),
                         (when.format(bad, "") + typo, "errors"), (when.format(bad, bad), "errors")):
        blocks.write_text(f"<configs>{patch}</configs>")
        found = check_mod(cfg, folder)
        stops = {k: [m for m in found[k] if m.startswith("blocks.xml:")] for k in ("errors", "warnings")}
        assert [k for k, v in stops.items() if v] == [level], patch
        assert ("testTypo" in stops[level][-1]) == (typo in patch)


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
        (folder / "ModInfo.xml").write_text(f'<xml><Name value="{name}"/><DisplayName value="{name}"/></xml>')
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


STATION_BLOCKS = """<configs>
  <append xpath="/blocks">
    <block name="testMegaBench">
      <property name="Extends" value="workbench"/>
      <property name="Class" value="StationMod.MegaBench, StationMod"/>
    </block>
    <block name="testColdBench">
      <property name="Extends" value="workbench" param1="HeatMapStrength"/>
      <property name="Class" value="StationMod.AdvancedWorkbench, StationMod"/>
    </block>
    <block name="testStatue">
      <property name="Extends" value="workbench"/>
      <property name="Class" value="StationMod.Statue, StationMod"/>
    </block>
  </append>
</configs>
"""


@pytest.mark.parametrize("trader, expected", [
    ("True", {"trader-working-station": ["testColdBench", "testMegaBench"]}),
    ("False", {"live-workstation": ["testMegaBench"]}),
])
def test_station_with_a_class_of_the_mods_own(mod, trader, expected):
    """A block whose C# class inherits from the game's workstation is a working station; the mod's DLL says so (#139)."""
    cfg, folder = mod
    (folder / "Config" / "blocks.xml").write_text(STATION_BLOCKS)
    shutil.copy(Path(__file__).parent / "data/station_mods/StationMod.dll", folder)
    from prefab_builder import Builder, paint
    from sdtdkit.poi.analyze import find, use_mod_of
    design = importlib.import_module("sdtdkit.poi.design")
    base = folder / "Prefabs/POIs/test_trader"
    base.parent.mkdir(parents=True)
    use_mod_of(base)                                     # so the builder knows the mod's blocks
    b = Builder(16, 6, 16)
    b.props = [("PrefabSize", "16, 6, 16"), ("YOffset", "0"), ("DifficultyTier", "0"), ("TraderArea", trader)]
    b.fill(0, 0, 0, 15, 0, 15, "concreteShapes:cube", 0, paint(2))
    for x, block in ((3, "testMegaBench"), (7, "testColdBench"), (11, "testStatue")):
        b.put(x, 1, 5, block, 0)
    b.save(str(base))
    found = design._workstations(design._Grid(cfg, find(cfg, str(base))))[1]
    assert {f["check"]: f["blocks"] for f in found} == expected
