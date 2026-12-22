"""Check a mod's XML patches offline: every patch applies, and names it references exist afterwards."""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path

from lxml import etree

from . import gamedata, mods, xmlpatch
from .config import Config, NotConfigured

# (file, xpath to the referencing attribute values, kind of name it must be). A block's or shape's Extends is checked
# by _blocks_stops instead: what it may name depends on where blocks.xml reads it.
REFERENCES = [
    ("recipes.xml", "//recipe/@name", "item_or_block"),
    ("recipes.xml", "//recipe/ingredient/@name", "item_or_block"),
    ("items.xml", "//item/property[@name='Extends']/@value", "item"),
    ("loot.xml", "//lootgroup/item/@name", "item_or_block"),
    ("loot.xml", "//item/@group", "lootgroup"),
    ("loot.xml", "//lootcontainer/@name", None),
    ("entityclasses.xml", "//entity_class/@extends", "entity"),
    ("traders.xml", "//trader_item_group/item/@name", "item_or_block"),
]
BUFF_REF = "//triggered_effect[@action='AddBuff' or @action='RemoveBuff']/@buff"


def _names(tree, xpath: str) -> set[str]:
    return {str(v) for v in tree.xpath(xpath)}


class _Index:
    def __init__(self, cfg: Config, mod_dirs: list[Path]):
        self.cfg, self.mod_dirs = cfg, mod_dirs
        self.trees: dict[str, object] = {}
        self.kinds: dict[tuple[str, bool], set[str]] = {}

    def tree(self, rel: str, patched: bool = True):
        key = (rel, patched)
        if key not in self.trees:
            if patched:
                self.trees[key], _ = gamedata.patched_tree(self.cfg, rel, self.mod_dirs)
            else:
                self.trees[key] = gamedata.vanilla_tree(self.cfg, rel)
        return self.trees[key]

    def kind(self, kind: str, patched: bool = True) -> set[str]:
        """The names of one kind, before or after patching (computed once per index)."""
        key = (kind, patched)
        if key not in self.kinds:
            self.kinds[key] = self._kind(kind, patched)
        return self.kinds[key]

    def _kind(self, kind: str, patched: bool) -> set[str]:
        if kind == "item":
            return _names(self.tree("items.xml", patched), "//item/@name")
        if kind == "block":
            return _names(self.tree("blocks.xml", patched), "//block/@name")
        if kind == "item_or_block":
            return self.kind("item", patched) | self.kind("block", patched)
        if kind == "lootgroup":
            return _names(self.tree("loot.xml", patched), "//lootgroup/@name")
        if kind == "entity":
            return _names(self.tree("entityclasses.xml", patched), "//entity_class/@name")
        if kind == "buff":
            return _names(self.tree("buffs.xml", patched), "//buff/@name")
        return set()


def _broken(index: _Index, patched: bool, files: set[str]) -> set[tuple[str, str, str]]:
    out = set()
    for rel, xp, kind in REFERENCES:
        if kind is None:
            continue
        known = index.kind(kind, patched)
        for v in _names(index.tree(rel, patched), xp):
            for name in (s.strip() for s in v.split(",")):
                if name and name not in known:
                    out.add((rel, xp, name))
    buffs = index.kind("buff", patched)
    for rel in files:
        try:
            tree = index.tree(rel, patched)
        except FileNotFoundError:
            continue
        for v in _names(tree, BUFF_REF):
            for name in (s.strip() for s in v.split(",")):
                if name and name not in buffs:
                    out.add((rel, BUFF_REF, name))
    return out


def _blocks_stops(cfg: Config, mod_dirs: list[Path]) -> tuple[list[str], list[str]]:
    """(errors, warnings) for where the game stops reading blocks.xml with these mods loaded, both empty when it reads
    it all. Each Extends must name a block registered by the time the game reads it, a family:shape variant included,
    and each shape's Extends is read again for every family whose filter takes that shape. A block of class
    CompositeTileEntity must have a feature, its own or inherited (GameData.blocks_stop does that walk).

    The kit can't tell some conditionals offline (gamepref() and the like), so it reads the file with all of those
    applied and again with none. A stop both ways is an error, and a stop one way only is a warning."""
    from .poi.analyze import _game
    game = _game(cfg)
    os.environ["SEVEN_DAYS_TO_DIE"] = str(game)             # the scripts' gamedata reads it, as in analyze._gamedata
    from .poi.scripts import gamedata as poi_gamedata
    poi_gamedata.GAME = str(game)

    def stop(unknown: bool):
        folder = gamedata.mod_config(cfg, game, [str(m) for m in mod_dirs], unknown)
        # another kit version sharing the cache may have just written a manifest without `unsure`: read both ways then
        unsure = json.loads((folder / "manifest.json").read_text()).get("unsure", True)
        return poi_gamedata.GameData(folder=str(folder)).blocks_stop(), unsure
    applied, unsure = stop(True)
    left_out = stop(False)[0] if unsure else applied
    found = [(s, how) for s, how in ((applied, "applied"), (left_out, "left out")) if s]
    if len(found) == 2 and _stop_key(applied) == _stop_key(left_out):
        return [_stop_message(applied)], []
    messages = [f"{_stop_message(s)} That's with every <conditional> the kit can't decide offline {how}." for s, how in found]
    return (messages, []) if len(found) == 2 else ([], messages)


def _stop_key(stop) -> tuple:
    return stop.element.get("name"), stop.shape, stop.reason, stop.missing


def _stop_message(stop) -> str:
    """The error for a GameData Stop: what the game throws, what never loads, and how to fix it."""
    name, at = stop.missing, f'<block name="{stop.element.get("name")}">'
    whose = f" (shape {stop.owner.get('name')!r} has that Extends)" if stop.owner.tag == "shape" else ""
    what = f"Its variant for shape {stop.shape!r}" if stop.shape is not None else "It"
    if stop.reason == "autoshape":
        return (f"blocks.xml: the game stops reading it at {at}. It extends the shape variant {name!r} and inherits "
                f"its AutoShape, and a block whose name has no ':' can't have one, so Block.Init throws an "
                f"IndexOutOfRangeException. {_lost('That block never loads', stop.later)} Add param1=\"AutoShape\" "
                f"to its Extends, or give it <property name=\"AutoShape\" value=\"None\"/>.")
    if stop.reason in ("composite", "features"):
        block = stop.element.get("name", "") + (f":{stop.shape}" if stop.shape is not None else "")
        thrown = (f"'Block {block} uses class BlockCompositeTileEntity but has no CompositeFeatures property'"
                  if stop.reason == "composite" else f"'Block \"{block}\": No CompositeFeatures specified!'")
        lost = _lost("That block never loads" if stop.shape is None
                     else f"The family's variants from {stop.shape!r} on never load", stop.later)
        return (f"blocks.xml: the game stops reading it at {at}. Its Class is CompositeTileEntity and it has no feature, "
                f"its own or inherited, so the game throws {thrown}. {lost} Give it or a block it extends a <property "
                f"class=\"CompositeFeatures\"> with at least one feature class in it, such as TEFeatureStorage. If it's "
                f"only a master for other blocks, set Class on the ones that have features instead.")
    if stop.reason == "drops":
        what += f" copies drops from its last Extends, {name!r}{whose}"
        thrown = "a NullReferenceException in Block.CopyDroppedFrom"
    else:
        what += f" extends {name!r}{whose}"
        thrown = f"'Could not find Extends block {name}'"
    lost = _lost(f"The family's variants from {stop.shape!r} on never load" if stop.shape is not None
                 else "That block never loads", stop.later)
    if not stop.defined_later:
        fix = f"No block {name!r} is registered before it: check the spelling, or whether a patch removes it."
    elif stop.shape is not None:
        fix = (f"Define {name!r} before {at}, for example with <insertBefore xpath=\"/blocks/block[1]\"> "
               "(then whatever it extends must come before it too).")
    else:
        fix = f"Define {name!r} before {at}."
    return (f"blocks.xml: the game stops reading it at {at}. {what}, which "
            f"{'is only defined further down' if stop.defined_later else 'names no block yet'}, so the game throws "
            f"{thrown}. {lost} {fix}")


def _lost(first: str, later: int) -> str:
    """The sentence saying what never loads once the game stops reading blocks.xml, `later` <block> elements early."""
    if not later:
        return f"{first}."
    rest = "nor does the next one" if later == 1 else f"nor do the {later} <block> elements after it"
    return f"{first}, {rest} (items, recipes, loot and biomes that name them then fail to load too)."


def _localization(mod_dir: Path, new_names: set[str], cfg: Config) -> dict:
    # The game reads Config/Localization.csv (Localization.MainLocalizationFilename); a .txt is ignored.
    f = mod_dir / "Config" / "Localization.csv"
    out: dict = {"file": str(f) if f.is_file() else None, "problems": []}
    if (mod_dir / "Config" / "Localization.txt").is_file():
        out["problems"].append("Config/Localization.txt is ignored by the game (it loads Localization.csv); rename it.")
    keys: set[str] = set()
    if f.is_file():
        text = f.read_text(encoding="utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
        if not rows or not rows[0] or rows[0][0].strip().lower() != "key":
            out["problems"].append("First line must be a header starting with 'Key' (e.g. Key,File,Type,UsedInMainMenu,NoTranslate,english,...).")
        else:
            width = len(rows[0])
            for i, r in enumerate(rows[1:], 2):
                if not r or not any(c.strip() for c in r):
                    continue
                if len(r) > width:
                    out["problems"].append(f"line {i}: {len(r)} columns, header has {width} (unquoted comma?)")
                if r[0] in keys:
                    out["problems"].append(f"line {i}: key {r[0]!r} appears twice")
                keys.add(r[0])
    vanilla_loc = gamedata.config_dir(cfg) / "Localization.csv"
    vkeys = set()
    if vanilla_loc.is_file():
        for r in csv.reader(io.StringIO(vanilla_loc.read_text(encoding="utf-8-sig", errors="replace"))):
            if r:
                vkeys.add(r[0])
    missing = sorted(n for n in new_names if n not in keys and n not in vkeys)
    if missing:
        out["new_names_without_localization"] = missing[:50]
    return out


def check_mod(cfg: Config, mod_dir: Path, deps: list[Path] | None = None) -> dict:
    mod_dir = mod_dir.resolve()
    result: dict = {"mod": str(mod_dir), "errors": [], "warnings": []}
    try:
        info = mods.mod_info(mod_dir)
        result["name"] = info["Name"]
    except mods.ModError as e:
        result["errors"].append(str(e))
        result["ok"] = False
        return result

    config = mod_dir / "Config"
    if not config.is_dir():
        result["ok"] = not result["errors"]
        result["note"] = "No Config folder: nothing to patch."
        return result

    vanilla_files = set(gamedata.list_files(cfg))
    includes = xmlpatch.included_files(config)
    patch_files = [p for p in sorted(config.rglob("*.xml")) if p.resolve() not in includes]
    ops: list[dict] = []
    touched: set[str] = set()
    # Patches apply in the game's load order, the same order gamedata.mod_config uses for the Extends check.
    game = gamedata.config_dir(cfg).parents[1]
    all_mods = sorted([*(deps or []), mod_dir], key=lambda m: gamedata.load_order(cfg, game, Path(m)))
    for f in patch_files:
        rel = f.relative_to(config).as_posix()
        try:
            xmlpatch.parse_file(f)
        except etree.XMLSyntaxError as e:
            result["errors"].append(f"{rel}: not valid XML: {e}")
            continue
        if rel not in vanilla_files:
            result["warnings"].append(f"{rel}: the game has no Data/Config/{rel}, so this file is never loaded.")
            continue
        touched.add(rel)
        _, results = gamedata.patched_tree(cfg, rel, all_mods)
        ops += [r for r in results if Path(r["file"]).resolve().is_relative_to(mod_dir)]

    for r in ops:
        r["file"] = str(Path(r["file"]).resolve().relative_to(mod_dir))
        where = f"{r['file']}:{r['line']} <{r['op']} xpath=\"{r['xpath']}\">"
        if r["status"] == "no_match":
            soft = r.get("inside_conditional") or r.get("after_conditional")
            note = (f" (in conditional {r['inside_conditional']})" if r.get("inside_conditional")
                    else " (it may depend on what an earlier conditional branch adds)" if r.get("after_conditional") else "")
            (result["warnings"] if soft else result["errors"]).append(f"{where} matches nothing{note}: the game logs 'did not apply'.")
        elif r["status"] in ("error", "unknown_op", "skipped"):
            result["errors"].append(f"{where} {r['message']}")
        elif r["matches"] > 1 and r["op"].lower() in ("set", "remove", "setattribute", "removeattribute"):
            result["warnings"].append(f"{where} matched {r['matches']} nodes; fine if meant, else tighten the xpath.")

    index = _Index(cfg, all_mods)
    if any((m / "Config" / f).is_file() for m in all_mods for f in ("blocks.xml", "shapes.xml")):
        try:
            errors, warnings = _blocks_stops(cfg, all_mods)
            result["errors"] += errors
            result["warnings"] += warnings
        except NotConfigured as e:          # it reads the game from an install with Data/Prefabs
            result["warnings"].append(f"Extends in blocks.xml and shapes.xml not checked: {e}")
    try:
        new_broken = _broken(index, True, touched) - _broken(index, False, touched)
        for rel, xp, name in sorted(new_broken):
            result["errors"].append(f"{rel}: {name!r} is referenced ({xp}) but no such name exists after patching.")
        new_names = (index.kind("item_or_block") - index.kind("item_or_block", False)) if touched & {"items.xml", "blocks.xml"} else set()
        result["localization"] = _localization(mod_dir, new_names, cfg)
        for p in result["localization"]["problems"]:
            result["errors"].append(f"Localization: {p}")
        if result["localization"].get("new_names_without_localization"):
            result["warnings"].append("New items/blocks with no Localization key (they show their raw name in game): "
                                      + ", ".join(result["localization"]["new_names_without_localization"][:15]))
    except FileNotFoundError as e:
        result["warnings"].append(str(e))

    result["patches"] = {"total": len(ops), "applied": sum(1 for r in ops if r["status"] == "ok"),
                         "files": sorted(touched)}
    result["ok"] = not result["errors"]
    return result
