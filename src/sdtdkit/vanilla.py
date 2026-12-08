"""Look things up in the game's own XML (optionally with mods applied), the way the game reads it.

Inheritance follows the game's loaders (v3.x):
- items and blocks: `<property name="Extends" value="parent" param1="excluded,props"/>` copies the
  parent's *properties* (never CreativeMode). Effect groups are NOT inherited (ItemClassesFromXml).
- entity classes: `extends="parent"` (with `ignore="..."`) copies properties AND effect groups.
"""

from __future__ import annotations

import copy
import csv
import io
import re
from functools import lru_cache
from pathlib import Path

from lxml import etree

from . import gamedata
from .config import Config

KINDS = {
    "item": ("items.xml", "item", "name"),
    "block": ("blocks.xml", "block", "name"),
    "entity": ("entityclasses.xml", "entity_class", "name"),
    "entitygroup": ("entitygroups.xml", "entitygroup", "name"),
    "buff": ("buffs.xml", "buff", "name"),
    "recipe": ("recipes.xml", "recipe", "name"),
    "lootgroup": ("loot.xml", "lootgroup", "name"),
    "lootcontainer": ("loot.xml", "lootcontainer", "name"),
    "quest": ("quests.xml", "quest", "id"),
    "modifier": ("item_modifiers.xml", "item_modifier", "name"),
    "perk": ("progression.xml", "perk", "name"),
    "skill": ("progression.xml", "skill", "name"),
    "attribute": ("progression.xml", "attribute", "name"),
    "book": ("progression.xml", "book_group", "name"),
    "sound": ("sounds.xml", "SoundDataNode", "name"),
    "material": ("materials.xml", "material", "id"),
    "shape": ("shapes.xml", "shape", "name"),
    "trader": ("traders.xml", "trader_info", "id"),
    "traderitems": ("traders.xml", "trader_item_group", "name"),
    "navobject": ("nav_objects.xml", "nav_object", "name"),
    "paint": ("painting.xml", "paint", "id"),
    "biome": ("biomes.xml", "biome", "name"),
    "workstation": ("workstations.xml", "workstation", "name"),
    "dialog": ("dialogs.xml", "dialog", "id"),
    "npc": ("npc.xml", "npc_info", "id"),
}


class VanillaError(Exception):
    pass


def _tree(cfg: Config, rel: str, mods: list[str] | None):
    if mods:
        tree, _ = gamedata.patched_tree(cfg, rel, [Path(m).resolve() for m in mods])
        return tree
    return gamedata.vanilla_tree(cfg, rel)


def _kind(kind: str) -> tuple[str, str, str]:
    k = kind.lower().rstrip("s") if kind.lower() not in KINDS else kind.lower()
    if k in KINDS:
        return KINDS[k]
    if kind.endswith(".xml"):
        return (kind, "*", "name")
    raise VanillaError(f"Unknown kind {kind!r}. Use one of {', '.join(KINDS)} or a config file name like 'qualityinfo.xml'.")


def _find(tree, tag: str, key: str, name: str) -> list:
    if tag == "*":
        return tree.xpath("//*[@name=$n or @id=$n]", n=name)
    return tree.xpath(f"//{tag}[@{key}=$n]", n=name)


def _props(el) -> list:
    return [c for c in el if isinstance(c.tag, str) and c.tag == "property"]


def _prop_key(p) -> str:
    return p.get("name") or ("class:" + (p.get("class") or ""))


def _merge_props(child, parent, excluded: set[str], parent_name: str):
    """Put the parent's properties the child does not set into the child, marked with a comment."""
    have = {_prop_key(p): p for p in _props(child)}
    first = _props(child)[0] if _props(child) else None
    for p in _props(parent):
        k = _prop_key(p)
        if k in excluded or (p.get("name") in excluded):
            continue
        if k in have:
            if p.get("class") and have[k].get("class"):  # class blocks merge one level deep
                inner = {_prop_key(x) for x in _props(have[k])}
                for x in _props(p):
                    if _prop_key(x) not in inner:
                        c = copy.deepcopy(x)
                        c.set("_from", parent_name)
                        have[k].append(c)
            continue
        c = copy.deepcopy(p)
        c.set("_from", parent_name)
        if first is not None:
            first.addprevious(c)
        else:
            child.insert(0, c)


def _resolve(tree, tag: str, key: str, el, kind: str, depth: int = 0) -> tuple[object, list[str]]:
    el = copy.deepcopy(el)
    chain: list[str] = []
    if depth > 20:
        return el, chain
    parent_name, excluded = None, set()
    if kind in ("item", "block"):
        ext = next((p for p in _props(el) if p.get("name") == "Extends"), None)
        if ext is not None:
            parent_name = ext.get("value")
            excluded = {"CreativeMode", "Extends"} | {s.strip() for s in (ext.get("param1") or "").split(",") if s.strip()}
    elif kind == "entity" and el.get("extends"):
        parent_name = el.get("extends")
        excluded = {"HideInSpawnMenu"} | {s.strip() for s in (el.get("ignore") or "").split(",") if s.strip()}
    if not parent_name:
        return el, chain
    found = _find(tree, tag, key, parent_name)
    if not found:
        chain.append(f"{parent_name} (MISSING: the game throws on load)")
        return el, chain
    parent, parent_chain = _resolve(tree, tag, key, found[-1], kind, depth + 1)
    chain += [parent_name] + parent_chain
    _merge_props(el, parent, excluded, parent_name)
    if kind == "entity":
        names = {g.get("name") for g in el if isinstance(g.tag, str) and g.tag == "effect_group"}
        for g in parent:
            if isinstance(g.tag, str) and g.tag == "effect_group" and g.get("name") not in names:
                c = copy.deepcopy(g)
                c.set("_from", parent_name)
                el.append(c)
    return el, chain


def get(cfg: Config, kind: str, name: str, resolved: bool = True, mods: list[str] | None = None) -> dict:
    rel, tag, key = _kind(kind)
    tree = _tree(cfg, rel, mods)
    found = _find(tree, tag, key, name)
    if not found:
        close = search(cfg, re.escape(name), kind=kind if kind in KINDS else None, limit=8, mods=mods)["results"]
        raise VanillaError(f"No {kind} named {name!r} in {rel}. Close matches: {[r['name'] for r in close] or 'none'}")
    out: dict = {"kind": kind, "name": name, "file": rel}
    if len(found) > 1 and kind != "recipe":
        out["note"] = f"{len(found)} definitions; the game uses the last one."
    els = found if kind == "recipe" else [found[-1]]
    xml = []
    for el in els:
        if resolved and kind in ("item", "block", "entity"):
            el2, chain = _resolve(tree, tag, key, el, kind)
            out["inherits_from"] = chain
            if kind in ("item", "block") and chain:
                out["inheritance_note"] = ("Properties marked _from=... come from the parent. Effect groups (stats, "
                                           "triggered effects) are NOT inherited for items/blocks; only listed here if the child has its own.")
            xml.append(gamedata.to_string(el2))
        else:
            xml.append(gamedata.to_string(el))
    out["xml"] = xml if len(xml) > 1 else xml[0]
    if kind in ("item", "block"):
        out["related"] = _related(cfg, name, mods)
    loc = localization(cfg).get(name)
    if loc:
        out["english"] = loc
    return out


def _related(cfg: Config, name: str, mods) -> dict:
    rec = _tree(cfg, "recipes.xml", mods)
    out = {
        "crafted_by_recipes": len(rec.xpath("//recipe[@name=$n]", n=name)),
        "used_as_ingredient_in": [r.get("name") for r in rec.xpath("//recipe[ingredient/@name=$n]", n=name)][:25],
        "loot_groups": [g.get("name") for g in _tree(cfg, "loot.xml", mods).xpath("//lootgroup[item/@name=$n]", n=name)][:25],
        "sold_in_trader_groups": [g.get("name") for g in _tree(cfg, "traders.xml", mods).xpath("//trader_item_group[item/@name=$n]", n=name)][:15],
    }
    unlock = []
    for rel in ("items.xml", "blocks.xml"):
        for p in _tree(cfg, rel, mods).xpath("//*[@name=$n]/property[@name='UnlockedBy']/@value", n=name):
            unlock.append(str(p))
    if unlock:
        out["unlocked_by"] = unlock
    return out


@lru_cache(maxsize=2)
def _localization(path: str, mtime: float) -> dict[str, str]:
    out = {}
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        rows = csv.reader(f)
        header = next(rows, [])
        try:
            en = [h.strip().lower() for h in header].index("english")
        except ValueError:
            return out
        for r in rows:
            if len(r) > en and r[0]:
                out[r[0]] = r[en]
    return out


def localization(cfg: Config) -> dict[str, str]:
    p = gamedata.config_dir(cfg) / "Localization.csv"
    return _localization(str(p), p.stat().st_mtime) if p.is_file() else {}


def search(cfg: Config, query: str, kind: str | None = None, limit: int = 40, mods: list[str] | None = None) -> dict:
    """Names matching a regex, plus names whose English display text matches (so 'Pistol' finds gunHandgunT1Pistol)."""
    rx = re.compile(query, re.I)
    kinds = [kind] if kind else ["item", "block", "entity", "buff", "lootgroup", "lootcontainer", "perk", "modifier",
                                  "quest", "sound", "entitygroup", "traderitems"]
    loc = localization(cfg)
    results, seen = [], set()
    for k in kinds:
        rel, tag, key = _kind(k)
        try:
            tree = _tree(cfg, rel, mods)
        except FileNotFoundError:
            continue
        for el in tree.xpath(f"//{tag}[@{key}]"):
            n = el.get(key)
            text = loc.get(n, "")
            if (rx.search(n) or (text and rx.search(text))) and (k, n) not in seen:
                seen.add((k, n))
                results.append({"kind": k, "name": n, **({"english": text} if text else {})})
                if len(results) >= limit:
                    return {"query": query, "results": results, "truncated": True}
    return {"query": query, "results": results}


def where_used(cfg: Config, name: str, limit: int = 60) -> dict:
    """Every element in every config file with an attribute value naming `name` (whole word)."""
    tok = re.compile(r"(?:^|[,\s;:|])" + re.escape(name) + r"(?:$|[,\s;:|])")
    hits = []
    for rel in gamedata.list_files(cfg):
        try:
            tree = gamedata.vanilla_tree(cfg, rel)
        except etree.XMLSyntaxError:
            continue
        for el in tree.iter():
            if not isinstance(el.tag, str):
                continue
            for attr, val in el.attrib.items():
                if val == name or tok.search(val):
                    owner = el.getparent()
                    while owner is not None and not (owner.get("name") or owner.get("id")):
                        owner = owner.getparent()
                    hits.append({
                        "file": rel, "line": el.sourceline, "element": el.tag, "attribute": attr,
                        "in": f"{owner.tag} {owner.get('name') or owner.get('id')}" if owner is not None else None,
                        "xml": etree.tostring(el, encoding="unicode", with_tail=False)[:300] if len(el) == 0 else f"<{el.tag} {attr}=\"{val[:120]}\" ...>",
                    })
                    break
            if len(hits) >= limit:
                return {"name": name, "hits": hits, "truncated": True}
    return {"name": name, "hits": hits}


def loot_sources(cfg: Config, name: str, limit: int = 40) -> dict:
    """Containers that can drop an item, via nested loot groups, with the attributes on each step.

    Exact odds also depend on gamestage templates (loot_prob_template / loot_quality_template) and the
    container's count; this shows the path so they can be read off.
    """
    tree = gamedata.vanilla_tree(cfg, "loot.xml")
    groups = {g.get("name"): g for g in tree.xpath("//lootgroup")}
    parents: dict[str, list[tuple[str, dict]]] = {}
    for g in tree.xpath("//lootgroup|//lootcontainer"):
        owner = ("container:" if g.tag == "lootcontainer" else "") + (g.get("name") or "")
        for it in g.xpath("item[@group]"):
            parents.setdefault(it.get("group"), []).append((owner, dict(it.attrib)))
    direct = []
    for g in tree.xpath("//lootgroup[item/@name=$n]|//lootcontainer[item/@name=$n]", n=name):
        for it in g.xpath("item[@name=$n]", n=name):
            direct.append((("container:" if g.tag == "lootcontainer" else "") + g.get("name"), dict(it.attrib), dict(g.attrib)))
    paths = []

    def walk(group: str, trail: list, depth=0):
        if len(paths) >= limit or depth > 12:
            return
        if group.startswith("container:"):
            paths.append(trail)
            return
        for owner, attrs in parents.get(group, []):
            walk(owner, trail + [{"via": owner, "entry": attrs}], depth + 1)
        if group not in parents:
            paths.append(trail + [{"via": "(not referenced by any container: may be used by code or quests)"}])

    for owner, attrs, gattrs in direct:
        walk(owner, [{"item_in": owner, "entry": attrs, "group": gattrs}])
    containers = sorted({p[-1]["via"] for p in paths if p and p[-1].get("via", "").startswith("container:")})
    blocks = []
    if containers:
        btree = gamedata.vanilla_tree(cfg, "blocks.xml")
        for c in containers[:20]:
            cname = c.split(":", 1)[1]
            blocks += [b.get("name") for b in btree.xpath("//block[.//property[@name='LootList' and @value=$n]]", n=cname)][:5]
    return {"item": name, "groups_with_item": len(direct), "containers": containers, "example_blocks": blocks[:30],
            "paths": paths[:limit], "templates_note": "loot_prob_template / loot_quality_template names are defined at the top of loot.xml."}


def files(cfg: Config) -> dict:
    return {"config_dir": str(gamedata.config_dir(cfg)), "files": gamedata.list_files(cfg), "kinds": {k: v[0] for k, v in KINDS.items()}}
