"""Read prefabs (POIs), measure them, compare them with what the game's own POIs of a tier look like, and lint
a POI mod for the mistakes that keep it out of world generation or out of the game."""

from __future__ import annotations

import functools
import hashlib
import html
import json
import os
import re
import statistics
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from ..config import Config, NotConfigured


class PrefabError(Exception):
    pass


def _game(cfg: Config) -> Path:
    for key in ("client_dir", "server_dir"):
        v = cfg.paths.get(key)
        if v and (Path(v) / "Data/Prefabs").is_dir():
            return Path(v)
    raise NotConfigured("No game install with Data/Prefabs configured. Run setup.")


# The mod folders (os.pathsep-separated) whose blocks the current call reads; None means the user's SDTDKIT_MODS.
# A ContextVar, not os.environ: each MCP tool call runs in a worker thread with its own copy of the caller's context
# (anyio.to_thread), so concurrent calls on prefabs from different mods can't swap each other's blocks. The scripts'
# gamedata.mod_dirs() reads it too, for the GameData that fronts and prefab_builder make in-process.
MODS: ContextVar[str | None] = ContextVar("sdtdkit_mods", default=None)


def active_mods() -> str:
    """The current call's mod list as SDTDKIT_MODS spells it (what subprocess scripts get in their environment)."""
    mods = MODS.get()
    return os.environ.get("SDTDKIT_MODS", "") if mods is None else mods


@contextmanager
def vanilla_only():
    """Measure vanilla POIs with the game's own config, whatever mods the call has: the cached vanilla baselines
    aren't keyed on mods. Also a decorator."""
    token = MODS.set("")
    try:
        yield
    finally:
        MODS.reset(token)


def mod_config(game: str, mods: list[str]) -> str:
    """The folder the POI scripts read blocks.xml, shapes.xml and painting.xml from with `mods` loaded (see
    sdtdkit.gamedata.mod_config). The scripts' gamedata.config_dir() calls this when it runs inside the kit."""
    from .. import gamedata
    from ..config import load
    return str(gamedata.mod_config(load(), Path(game), mods))


def _gamedata(cfg: Config):
    """The game's blocks, shapes and paints with the current call's mods loaded. Cached per mod set, so interleaved
    calls don't reload."""
    game = str(_game(cfg))
    os.environ["SEVEN_DAYS_TO_DIE"] = game
    from .scripts import gamedata
    gamedata.GAME = game
    return gamedata.current()


def use_mod_of(base: Path) -> Path | None:
    """When a prefab lives inside a mod (a folder above it holds ModInfo.xml), the current call's mods are the user's
    SDTDKIT_MODS plus that mod, so its blocks are known to every check and render; for any other prefab, just the
    user's list (a long-running process opens many prefabs). Returns the mod folder."""
    mods = [p for p in os.environ.get("SDTDKIT_MODS", "").split(os.pathsep) if p]
    mod = next((p for p in Path(base).resolve().parents if (p / "ModInfo.xml").is_file()), None)
    if mod is not None and str(mod) not in mods:
        mods.append(str(mod))
    MODS.set(os.pathsep.join(mods))
    return mod


# --- finding prefabs --------------------------------------------------------------------------

def search_roots(cfg: Config) -> list[Path]:
    roots = [_game(cfg) / "Data/Prefabs"]
    for key in ("client_dir", "server_dir"):
        v = cfg.paths.get(key)
        if v and (Path(v) / "Mods").is_dir():
            roots += sorted(Path(v, "Mods").glob("*/Prefabs"))
    return roots


def find(cfg: Config, name_or_path: str) -> Path:
    """A prefab's base path (no extension) from a path, a base path, or a bare prefab name."""
    p = Path(name_or_path).expanduser()
    for cand in (p, p.with_suffix("") if p.suffix in (".tts", ".xml", ".nim", ".ins", ".mesh", ".jpg") else None):
        if cand is not None and cand.with_name(cand.name + ".tts").is_file():
            use_mod_of(cand)
            return cand
    if p.suffix == ".tts" and p.is_file():
        use_mod_of(p)
        return p.with_suffix("")
    hits = []
    for root in search_roots(cfg):
        hits += list(root.rglob(f"{p.name}.tts"))
    if not hits:
        raise PrefabError(f"No prefab {name_or_path!r} in the game's Data/Prefabs or any Mods/*/Prefabs.")
    use_mod_of(hits[0])
    return hits[0].with_suffix("")


# --- reading ----------------------------------------------------------------------------------

# A tag missing its '>', or a value missing its closing quote, ends at the next '<' instead of eating the next tag.
_PROPERTY_TAG = re.compile(r'<property\b((?:[^<>"]|"[^<"]*")*)')
_ATTRIBUTE = re.compile(r'([\w:.-]+)\s*=\s*"([^"]*)"')


def xml_props(base: Path) -> dict[str, str]:
    """A prefab's .xml properties, name -> value, read the way the game does (DynamicProperties.Load): only the
    root's own <property> elements, attributes in any order, a repeated name keeps its last value, and the `class`
    groups (Stats, IndexedBlockOffsets) are not properties. A property with no value is left out, so callers use
    their default (the game reads an empty YOffset as 0, like a missing one). A file ElementTree can't parse falls
    back to reading every <property> tag, so a broken prefab still reports what it can."""
    f = base.with_name(base.name + ".xml")
    if not f.is_file():
        return {}
    try:
        tags = [p.attrib for p in ET.parse(f).getroot().findall("property") if "class" not in p.attrib]
    except (ET.ParseError, LookupError, ValueError):   # the last two: an encoding= Python can't or expat won't read
        text = f.read_text(encoding="utf-8", errors="replace")
        tags = [{k: html.unescape(v) for k, v in _ATTRIBUTE.findall(m)} for m in _PROPERTY_TAG.findall(text)]
    return {a["name"]: a["value"] for a in tags if a.get("name") and "value" in a}


def _sleepers(props: dict) -> dict:
    sizes = [s for s in props.get("SleeperVolumeSize", "").split("#") if s.strip()]
    groups = [g.strip() for g in props.get("SleeperVolumeGroup", "").split(",") if g.strip()]
    lo = hi = 0
    names = Counter()
    for i in range(0, len(groups) - 2, 3):
        names[groups[i]] += 1
        try:
            lo += int(groups[i + 1])
            hi += int(groups[i + 2])
        except ValueError:
            pass
    return {"volumes": len(sizes), "spawn_min": lo, "spawn_max": hi, "groups": dict(names.most_common(8))}


def census(cfg: Config, base: Path) -> dict:
    """Block counts by role, from the .tts and .blocks.nim (multi-block children are not stored, so not counted)."""
    from .scripts.tts import Prefab, read_nim
    import numpy as np

    tts = base.with_name(base.name + ".tts")
    nim = base.with_name(base.name + ".blocks.nim")
    if not nim.is_file():
        raise PrefabError(f"{nim.name} is missing: the game can't map block ids without it.")
    pf = Prefab(str(tts))
    _, names = read_nim(str(nim))
    raw = pf.blocks.reshape(-1)
    parents = raw[(raw & 0xFFFF) != 0]
    parents = parents[(parents & (1 << 30)) == 0]
    ids, counts = np.unique(parents & 0xFFFF, return_counts=True)
    gd = _gamedata(cfg)
    by_name = Counter()
    roles = Counter()
    unknown = []
    for bid, n in zip(ids.tolist(), counts.tolist()):
        name = names.get(bid, f"#{bid}")
        by_name[name] += n
        base_name = name.split(":", 1)[0]
        if base_name not in gd.blocks:
            unknown.append(name)
            continue
        for role in _traits(gd, base_name):
            roles[role] += n
    return {
        "size": [pf.sx, pf.sy, pf.sz],
        "blocks": int(parents.size),
        "distinct_blocks": len(by_name),
        "roles": dict(roles),
        "top_blocks": dict(by_name.most_common(15)),
        **({"unknown_block_names": unknown[:30]} if unknown else {}),
    }


def _traits(gd, base: str, depth: int = 0) -> set:
    """Roles of a block from its whole property tree, following Extends (composite parts like
    TEFeatureStorage/LootList and TEFeatureDoor are nested and usually inherited)."""
    cache = vars(gd).setdefault("_roles", {})         # per GameData: a block's name means another thing in each mod
    if base in cache:
        return cache[base]
    node = gd.blocks.get(base)
    out: set = set()
    if node is None or depth > 15:
        return out
    names, classes, values = set(), set(), {}
    for p in node.iter("property"):
        if p.get("class"):
            classes.add(p.get("class"))
        if p.get("name"):
            names.add(p.get("name"))
            values[p.get("name")] = p.get("value") or ""
    parent = values.get("Extends")
    if parent and parent != base:
        out |= _traits(gd, parent, depth + 1)
    cls = values.get("Class", "")
    tags = values.get("FilterTags", "")
    if "LootList" in names:
        out.add("loot_containers")
    if "TEFeatureDoor" in classes or "Door" in cls:
        out.add("doors")
    if cls == "Sleeper":
        out.add("sleeper_blocks")
    if cls in ("Light", "PoweredLight", "Spotlight"):
        out.add("lights")
    if cls in ("Generator", "Powered", "PowerSource") or "TEFeaturePowerSource" in classes:
        out.add("power")
    if "SC_traps" in tags:
        out.add("traps")
    if "SC_treasureRoom" in tags:
        out.add("treasure_room_blocks")
    if "CreativeMode" in values and values["CreativeMode"] == "Player" and "loot_containers" in out:
        out.add("player_storage")
    cache[base] = out
    return out


def info(cfg: Config, name_or_path: str, with_census: bool = True) -> dict:
    base = find(cfg, name_or_path)
    props = xml_props(base)
    files = sorted(p.name for p in base.parent.glob(base.name + ".*"))
    out = {
        "prefab": base.name,
        "path": str(base),
        "files": files,
        "difficulty_tier": props.get("DifficultyTier"),
        "size": props.get("PrefabSize"),
        "y_offset": props.get("YOffset"),
        "tags": props.get("Tags"),
        "theme_tags": props.get("ThemeTags"),
        "quest_tags": props.get("QuestTags"),
        "zoning": props.get("Zoning"),
        "allowed_townships": props.get("AllowedTownships"),
        "allowed_biomes": props.get("AllowedBiomes"),
        "duplicate_repeat_distance": props.get("DuplicateRepeatDistance"),
        "sleepers": _sleepers(props),
        "trigger_volumes": len([s for s in props.get("TriggerVolumeSize", "").split("#") if s.strip()]),
        "poi_markers": Counter(t.strip() for t in props.get("POIMarkerType", "").split(",") if t.strip()),
    }
    if with_census:
        try:
            out["census"] = census(cfg, base)
        except PrefabError as e:
            out["census_error"] = str(e)
    return out


# --- tier statistics from the game's own POIs ---------------------------------------------------

def _pct(values: list[float]) -> dict:
    if not values:
        return {}
    v = sorted(values)
    q = lambda f: v[min(len(v) - 1, int(round(f * (len(v) - 1))))]
    return {"min": v[0], "p25": q(0.25), "median": q(0.5), "p75": q(0.75), "max": v[-1]}


def _vanilla_stamp(poi_dir: Path) -> str:
    """An in-place edit changes the file's timestamp, but leaves its directory timestamp alone."""
    digest = hashlib.blake2b(digest_size=12)
    with os.scandir(poi_dir) as files:
        for entry in sorted(files, key=lambda f: f.name):
            if entry.name.endswith((".tts", ".blocks.nim", ".xml", ".ins")):
                st = entry.stat()
                digest.update(f"{entry.name}:{st.st_size}:{st.st_mtime_ns}\n".encode())
    return digest.hexdigest()


POI = Path(__file__).resolve().parent
TIER_CODE = ("analyze.py", "scripts/tts.py", "scripts/gamedata.py")     # the kit files tier_spec's figures come from


def _code_key(files: tuple[str, ...]) -> str:
    """A hash of the kit files (paths under sdtdkit/poi) a cache is computed by, for its file name: editing any of
    them builds the cache again, and two checkouts with different code never share a file. Each cache lists its own
    files beside it; add one there when its figures start depending on it. Data files are read each call, as the
    code reads them. Python files are hashed once per process, as the code it runs: a long-running MCP server goes
    on running what it imported, so restart it after editing the scan."""
    digest = hashlib.blake2b(digest_size=8)
    for f in files:
        digest.update(f"{f}:{_loaded(f) if f.endswith('.py') else _digest(POI / f)}\n".encode())
    return digest.hexdigest()


@functools.cache
def _loaded(f: str) -> str:
    """A kit Python file's hash as this process first read it."""
    return _digest(POI / f)


def _digest(path: Path) -> str:
    return hashlib.blake2b(path.read_bytes(), digest_size=16).hexdigest()


@vanilla_only()
def tier_spec(cfg: Config, tier: int, with_census: bool = True, refresh: bool = False) -> dict:
    """What the game's own POIs of one DifficultyTier look like: sizes, sleepers, quest types, loot."""
    poi_dir = _game(cfg) / "Data/Prefabs/POIs"
    stamp = _vanilla_stamp(poi_dir)
    cache = cfg.cache_dir / "poi" / f"tier{tier}-{stamp}-{_code_key(TIER_CODE)}-{int(with_census)}.json"
    if cache.is_file() and not refresh:
        return json.loads(cache.read_text())
    rows = []
    for x in sorted(poi_dir.glob("*.xml")):
        if x.stem.endswith("_signs"):
            continue
        props = xml_props(x.with_suffix(""))
        if props.get("DifficultyTier") != str(tier):
            continue
        try:
            sx, sy, sz = (int(s) for s in props.get("PrefabSize", "0,0,0").split(","))
        except ValueError:
            continue
        row = {"name": x.stem, "size": [sx, sy, sz], "footprint": sx * sz, "tags": props.get("Tags", ""),
               "quest_tags": props.get("QuestTags", ""), "theme": props.get("ThemeTags", ""), **_sleepers(props)}
        if with_census and x.with_suffix(".tts").is_file():
            try:
                c = census(cfg, x.with_suffix(""))
                row["roles"] = c["roles"]
                row["blocks"] = c["blocks"]
            except Exception:  # a few odd vanilla prefabs; skip them for stats
                pass
        rows.append(row)
    if not rows:
        raise PrefabError(f"No vanilla POIs with DifficultyTier {tier}.")
    n = len(rows)
    count = lambda key: Counter(t.strip() for r in rows for t in r[key].split(",") if t.strip())
    spec = {
        "tier": tier,
        "vanilla_pois": n,
        "width_x": _pct([r["size"][0] for r in rows]),
        "depth_z": _pct([r["size"][2] for r in rows]),
        "height_y": _pct([r["size"][1] for r in rows]),
        "sleeper_volumes": _pct([r["volumes"] for r in rows]),
        "sleeper_spawns_max": _pct([r["spawn_max"] for r in rows]),
        "quest_tags_share": {k: f"{v / n:.0%}" for k, v in count("quest_tags").most_common()},
        "zone_tags_share": {k: f"{v / n:.0%}" for k, v in count("tags").most_common(12)},
        "theme_tags_share": {k: f"{v / n:.0%}" for k, v in count("theme").most_common(8)},
    }
    if with_census:
        have = [r for r in rows if "roles" in r]
        for role in ("loot_containers", "sleeper_blocks", "doors", "traps", "treasure_room_blocks", "lights"):
            spec[role] = _pct([r["roles"].get(role, 0) for r in have])
        spec["blocks_total"] = _pct([r.get("blocks", 0) for r in have])
    med = statistics.median(r["footprint"] for r in rows)
    spec["typical_examples"] = [
        {"name": r["name"], "size": r["size"], "sleeper_volumes": r["volumes"], "quest_tags": r["quest_tags"], "tags": r["tags"]}
        for r in sorted(rows, key=lambda r: abs(r["footprint"] - med))[:6]]
    spec["how_to_use"] = ("Aim for the p25-p75 band of each figure. Look at typical_examples with `7dtd-kit poi info "
                          "<name>` or `poi render`. Quest tags need matching content: clear/infested need sleeper volumes, "
                          "fetch needs a quest loot container, restore_power needs a generator setup.")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(spec, indent=1))
    return spec


def compare(cfg: Config, name_or_path: str, tier: int | None = None) -> dict:
    """Where a prefab sits against the game's POIs of its tier (or the given tier)."""
    i = info(cfg, name_or_path)
    t = tier if tier is not None else int(i["difficulty_tier"] or 0)
    spec = tier_spec(cfg, t)
    sx, sy, sz = i["census"]["size"] if "census" in i else (0, 0, 0)
    mine = {
        "width_x": sx, "depth_z": sz, "height_y": sy,
        "sleeper_volumes": i["sleepers"]["volumes"], "sleeper_spawns_max": i["sleepers"]["spawn_max"],
        **{k: i.get("census", {}).get("roles", {}).get(k, 0) for k in ("loot_containers", "sleeper_blocks", "doors", "traps", "treasure_room_blocks", "lights")},
    }
    verdict = {}
    for k, v in mine.items():
        band = spec.get(k)
        if not band:
            continue
        where = "below the usual range" if v < band["p25"] else "above the usual range" if v > band["p75"] else "typical"
        if v < band["min"] or v > band["max"]:
            where = "outside every vanilla POI of this tier"
        verdict[k] = {"value": v, "tier_p25_p75": [band["p25"], band["p75"]], "verdict": where}
    return {"prefab": i["prefab"], "tier": t, "compared_with": spec["vanilla_pois"], "figures": verdict,
            "quest_tags": i["quest_tags"], "tier_quest_tags_share": spec["quest_tags_share"]}


# --- lint -------------------------------------------------------------------------------------

# World generation fills a town lot (a POISpawn marker in a street tile) with a prefab whose footprint, either way
# round, is no bigger than the lot and no smaller than it: the lot sizes are Marker.MarkerSizes (v3.5). Only the
# rural districts (spawn_custom_size_prefabs in rwgmixer.xml) take anything bigger than the next lot size down, and
# wilderness POIs are placed on open ground at any size. So a 48x58 commercial POI is never placed at all.
LOT_SIZES = (25, 42, 60, 100)
TOWN_DISTRICTS = {"commercial", "industrial", "residential", "downtown", "countrytown", "countryresidential", "oldwest",
                  "gateway"}


def lot_tag_problem(tags: str) -> tuple[str, str] | None:
    """Country-town street tiles tag every lot "nodiagonal" or "diagonal" (v3.5: 26 and 11 lots), and a lot with
    tags only takes a prefab carrying one of them, so a countrytown POI without either never lands in one."""
    t = {x.strip().lower() for x in tags.split(",") if x.strip()}
    if "countrytown" not in t or t & {"nodiagonal", "diagonal"}:
        return None
    other = sorted(t & (TOWN_DISTRICTS | {"rural", "wilderness"}) - {"countrytown"})
    msg = ("Tags has countrytown but neither nodiagonal nor diagonal: every country-town lot is tagged one or the "
           "other and only takes a prefab with that tag (vanilla tags its country-town POIs \"countrytown, "
           "nodiagonal\"), so it never spawns in a country town. Add nodiagonal (an untagged lot elsewhere still "
           "takes it).")
    return ("warn" if other else "error"), msg


def lot_size_problem(tags: str, sx: int, sz: int) -> tuple[str, str] | None:
    """('error' | 'warn', message) when the footprint keeps a POI out of the town lots its Tags ask for."""
    t = {x.strip().lower() for x in tags.split(",") if x.strip()}
    town = sorted(t & TOWN_DISTRICTS)
    if not town or (sx == sz and sx in LOT_SIZES):
        return None
    fit = next((s for s in LOT_SIZES if s >= max(sx, sz)), None)
    pad = f"Pad the footprint to {fit}x{fit} (ground or air round the building) and set PrefabSize to match" if fit else \
        "No town lot is that big"
    where = "rural lots and the wilderness" if t & {"rural", "wilderness"} else None
    msg = (f"{sx}x{sz} is not a town lot size ({', '.join(f'{s}x{s}' for s in LOT_SIZES)}), and the {', '.join(town)} "
           f"districts in Tags only take a prefab exactly that size, so world generation never puts it in a town. {pad}.")
    if where:
        return "warn", msg[:-1] + f"; as it is, it can only spawn in {where}."
    return "error", msg

def lint(cfg: Config, path: str) -> dict:
    """Problems that keep a POI out of the game or out of world generation. `path` is a mod folder or a prefab."""
    from .mesh import stale
    p = Path(path).expanduser().resolve()
    errors, warnings, prefabs = [], [], []
    if (p / "ModInfo.xml").is_file() or p.is_dir() and not list(p.glob("*.tts")):
        mod = p
        use_mod_of(mod / "ModInfo.xml")                     # the mod's own blocks
        if not (mod / "ModInfo.xml").is_file():
            errors.append(f"{mod} has no ModInfo.xml: the game only loads prefabs from folders that are mods.")
        if (mod / "prefabs").is_dir() and not (mod / "Prefabs").is_dir():
            errors.append("Folder is 'prefabs' but the game looks for 'Prefabs' (case matters on Linux servers).")
        prefabs = sorted(x.with_suffix("") for x in mod.rglob("*.tts"))
        for b in prefabs:
            rel = b.relative_to(mod).as_posix()
            if not rel.startswith("Prefabs/"):
                errors.append(f"{rel}.tts is outside Prefabs/: the game will not find it (use Prefabs/POIs/).")
    else:
        prefabs = [find(cfg, str(p))]
    gd = None
    for b in prefabs:
        name = b.name
        for ext, why in ((".xml", "properties (size, tags, tier, sleepers)"), (".blocks.nim", "block id map")):
            if not b.with_name(name + ext).is_file():
                errors.append(f"{name}: {name}{ext} missing ({why}).")
        for ext, why in ((".ins", "decoration/instance data"), (".mesh", "distant mesh: without one nothing stands there from far away; `7dtd-kit poi mesh` builds it"), (".jpg", "preview image")):
            if not b.with_name(name + ext).is_file():
                warnings.append(f"{name}: no {name}{ext} ({why}).")
        if stale(b):
            warnings.append(f"{name}: {name}.mesh is older than {name}.tts, so from far away the game may show the building "
                            "as it was. If its outside changed, rebuild it with `7dtd-kit poi mesh`.")
        props = xml_props(b)
        if not props:
            continue
        if not props.get("Tags"):
            errors.append(f"{name}: no Tags property, so world generation never places it (e.g. 'wilderness', 'rural', 'downtown').")
        if "YOffset" not in props:
            warnings.append(f"{name}: no YOffset. Vanilla sets it to minus the number of ground layers at the border; without it the POI may sit proud of the terrain.")
        tier = props.get("DifficultyTier")
        if tier is None:
            warnings.append(f"{name}: no DifficultyTier (quests and the trader use it; vanilla uses 0-5).")
        qt = {t.strip() for t in props.get("QuestTags", "").split(",") if t.strip()}
        sl = _sleepers(props)
        if qt & {"clear", "infested"} and sl["volumes"] == 0:
            errors.append(f"{name}: QuestTags has clear/infested but there are no sleeper volumes to clear.")
        if "wilderness" in props.get("Tags", "") and "RoadExit" not in props.get("POIMarkerType", ""):
            warnings.append(f"{name}: wilderness POI without a RoadExit POI marker; vanilla puts one in front of the entrance so a road connects.")
        if "wilderness" in props.get("Tags", "") and not props.get("DuplicateRepeatDistance"):
            warnings.append(f"{name}: no DuplicateRepeatDistance (vanilla wilderness POIs use 2000 to stop clusters).")
        try:
            sx, sy, sz = (int(s) for s in props.get("PrefabSize", "").split(","))
            if max(sx, sz) > 150:
                warnings.append(f"{name}: {sx}x{sz} is wider than 150; world generation refuses prefabs that large in most tiles.")
            for msg in (lot_size_problem(props.get("Tags", ""), sx, sz), lot_tag_problem(props.get("Tags", ""))):
                if msg:
                    (errors if msg[0] == "error" else warnings).append(f"{name}: {msg[1]}")
            from .scripts.tts import Prefab
            pf = Prefab(str(b.with_name(name + ".tts")))
            if (pf.sx, pf.sy, pf.sz) != (sx, sy, sz):
                errors.append(f"{name}: PrefabSize {sx},{sy},{sz} in the XML does not match the .tts ({pf.sx},{pf.sy},{pf.sz}).")
        except (ValueError, FileNotFoundError):
            pass
        try:
            c = census(cfg, b)
            if c.get("unknown_block_names"):
                warnings.append(f"{name}: blocks not in the game's blocks.xml (fine if a mod that loads with it adds them; "
                                f"otherwise they turn into air or errors): {', '.join(c['unknown_block_names'][:10])}")
            if tier and tier.isdigit():
                spec = tier_spec(cfg, int(tier))
                for k in ("loot_containers", "sleeper_blocks"):
                    band = spec.get(k)
                    v = c["roles"].get(k, 0)
                    if band and (v < band["min"] or v > band["max"]):
                        warnings.append(f"{name}: {k}={v} is outside every vanilla tier-{tier} POI ({band['min']}-{band['max']}).")
        except PrefabError as e:
            errors.append(f"{name}: {e}")
    return {"checked": [str(b) for b in prefabs], "ok": not errors, "errors": errors, "warnings": warnings}
