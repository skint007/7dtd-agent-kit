"""Check a mod's XML patches offline: every patch applies, and names it references exist afterwards."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from lxml import etree

from . import gamedata, mods, xmlpatch
from .config import Config

# (file, xpath to the referencing attribute values, kind of name it must be)
REFERENCES = [
    ("recipes.xml", "//recipe/@name", "item_or_block"),
    ("recipes.xml", "//recipe/ingredient/@name", "item_or_block"),
    ("items.xml", "//item/property[@name='Extends']/@value", "item"),
    ("blocks.xml", "//block/property[@name='Extends']/@value", "block"),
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

    def tree(self, rel: str, patched: bool = True):
        key = (rel, patched)
        if key not in self.trees:
            if patched:
                self.trees[key], _ = gamedata.patched_tree(self.cfg, rel, self.mod_dirs)
            else:
                self.trees[key] = gamedata.vanilla_tree(self.cfg, rel)
        return self.trees[key]

    def kind(self, kind: str, patched: bool = True) -> set[str]:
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
    all_mods = list(deps or []) + [mod_dir]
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
