"""Tests that need no game install."""

import json
from pathlib import Path

import pytest
from lxml import etree

from sdtdkit import logs, mods, vdf, xmlpatch
from sdtdkit.config import Config
from sdtdkit.server import set_properties


def test_vdf_libraryfolders():
    text = '''"libraryfolders"
{
    "0" { "path" "/home/u/.local/share/Steam" "apps" { "228980" "1" } }
    "1" { "path" "D:\\\\SteamLibrary" "apps" { "251570" "2" } }  // comment
}'''
    data = vdf.loads(text)["libraryfolders"]
    assert data["1"]["path"] == "D:\\SteamLibrary"
    assert "251570" in data["1"]["apps"]


def _apply(target: str, patch: str):
    tree = etree.ElementTree(etree.fromstring(target))
    run = xmlpatch.PatchRun()
    xmlpatch.apply_root(tree, etree.fromstring(patch), Path("Config/items.xml"), Path("."), run)
    return tree, run.results


ITEMS = '<items><item name="a"><property name="Tags" value="x,y"/></item><item name="b"/></items>'


def test_patch_ops_match_game_semantics():
    tree, res = _apply(ITEMS, '''<configs>
      <append xpath="/items"><item name="c"/></append>
      <setattribute xpath="/items/item[@name='c']" name="hidden">true</setattribute>
      <set xpath="/items/item[@name='a']/property[@name='Tags']/@value">z</set>
      <csv xpath="/items/item[@name='a']/property[@name='Tags']/@value" op="add">w</csv>
      <remove xpath="/items/item[@name='b']"/>
      <remove xpath="/items/item[@name='nope']"/>
      <removeattribute xpath="/items/item[@name='a']"/>
      <bogus xpath="/items"/>
    </configs>''')
    statuses = [r.status for r in res]
    # removeattribute on an element throws in the game, which abandons the rest of the file.
    assert statuses == ["ok", "ok", "ok", "ok", "ok", "no_match", "error", "skipped"]
    assert tree.xpath("//item[@name='c']/@hidden") == ["true"]
    assert tree.xpath("//item[@name='a']/property/@value") == ["z,w"]
    assert not tree.xpath("//item[@name='b']")


def test_prepend_reverses_and_csv_rules():
    tree, res = _apply(ITEMS, '''<configs>
      <prepend xpath="/items"><item name="p1"/><item name="p2"/></prepend>
      <csv xpath="/items/item[@name='a']/property/@value" op="remove">*y</csv>
      <csv xpath="/items/item[@name='a']/property/@value" op="add">*q</csv>
      <set xpath="/items/item[@name='a']/@name">never</set>
    </configs>''')
    assert [r.status for r in res] == ["ok", "ok", "error", "skipped"]
    assert tree.xpath("/items/item/@name")[:2] == ["p2", "p1"]
    assert tree.xpath("//item[@name='a']/property/@value") == ["x"]


def test_conditional_misses_are_marked():
    _, res = _apply(ITEMS, '''<configs><conditional><if cond="mod_loaded('X')">
        <set xpath="/items/item[@name='zz']/@name">q</set></if></conditional></configs>''')
    assert res[0].status == "no_match" and res[0].conditional


def test_log_parse_noise_and_mod_report():
    text = "\n".join([
        "2026-12-07T16:11:58 0.5 INF [MODS]   Trying to load from folder: 'my-mod'",
        "2026-12-07T16:11:58 0.6 INF [MODS]     Loaded Mod: MyMod (1.0)",
        "2026-12-07T16:11:59 1.0 ERR IOException in TelnetClient_127.0.0.1:5000: Unable to write data",
        '2026-12-07T16:12:00 2.0 WRN XML patch for "items.xml" from mod "MyMod" did not apply: <set xpath="/x" (line 3 at pos 4)',
        "2026-12-07T16:12:01 3.0 EXC Extends item nope is not specified for item myThing'",
        "  at ItemClassesFromXml.parseItem ()",
    ])
    entries = logs.parse(text)
    assert entries[2].is_noise and not entries[4].is_noise
    assert entries[4].extra == ["  at ItemClassesFromXml.parseItem ()"]
    rep = logs.mod_report(entries, ["MyMod"], ["my-mod"], assemblies=["'myThing'", " myThing'"])
    assert rep["mods"]["MyMod"]["loaded"]
    assert rep["xml_patches_not_applied"][0]["file"] == "items.xml"
    assert len(rep["errors_mentioning_mod"]) == 1


def test_set_properties_ignores_commented_copies():
    text = '''<ServerSettings>
  <!-- <property name="UserDataFolder" value="absolute_path"/> -->
  <property name="ServerPort" value="26900"/>
</ServerSettings>'''
    out = set_properties(text, {"UserDataFolder": "/tmp/x", "ServerPort": 27510})
    assert '<!-- <property name="UserDataFolder" value="absolute_path"/> -->' in out
    assert '<property name="UserDataFolder" value="/tmp/x"/>' in out
    assert 'value="27510"' in out


def _mod(tmp: Path, name="m") -> Path:
    d = tmp / name
    (d / "Config").mkdir(parents=True)
    (d / "ModInfo.xml").write_text('<xml><Name value="M"/><DisplayName value="M"/><Version value="1"/></xml>')
    (d / "Config" / "items.xml").write_text("<configs/>")
    (d / "M.csproj").write_text("x")
    return d


def test_deploy_excludes_sources_and_protects_foreign_copies(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src = _mod(tmp_path)
    dest = tmp_path / "Mods"
    dest.mkdir()
    (dest / "m").mkdir()
    (dest / "m" / "mine.txt").write_text("user edit")
    with pytest.raises(mods.ModError):
        mods.deploy(Config(), src, dest)
    res = mods.deploy(Config(), src, dest, force=True)
    assert res["files"] == 2
    assert not (dest / "m" / "M.csproj").exists()
    # A copy we made can be replaced; once edited by hand it is protected again.
    mods.deploy(Config(), src, dest)
    (dest / "m" / "ModInfo.xml").write_text("changed")
    with pytest.raises(mods.ModError):
        mods.deploy(Config(), src, dest)
    marker = json.loads((dest / "m" / mods.MARKER).read_text())
    assert "ModInfo.xml" in marker["files"]


def test_legacy_modinfo_is_explained(tmp_path):
    d = tmp_path / "old"
    d.mkdir()
    (d / "ModInfo.xml").write_text('<xml><ModInfo><Name value="Old"/></ModInfo></xml>')
    with pytest.raises(mods.ModError, match="legacy"):
        mods.mod_info(d)


def test_deploy_refuses_when_source_is_the_installed_copy(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    mods_dir = tmp_path / "Mods"
    src = _mod(mods_dir, "m")
    with pytest.raises(mods.ModError, match="already is the copy"):
        mods.deploy(Config(), src, mods_dir, force=True)
    assert (src / "ModInfo.xml").is_file()


def test_bridge_rpc_method_names_are_unique():
    import re
    src = (Path(__file__).parents[1] / "bridge/src/Rpc.cs").read_text()
    names = re.findall(r'^\s*\["([a-z_]+)"\] = \(', src, re.M)
    dupes = {n for n in names if names.count(n) > 1}
    assert not dupes, f"duplicate bridge methods (the later one silently wins): {dupes}"


def test_bridge_params_accept_json_or_pairs():
    from sdtdkit.cli import _params
    assert _params(['{"command": "lp"}']) == {"command": "lp"}
    assert _params(["pos=[-300,67,200]", "class=zombieBoe", "count=2", "hold=true"]) == \
        {"pos": [-300, 67, 200], "class": "zombieBoe", "count": 2, "hold": True}
