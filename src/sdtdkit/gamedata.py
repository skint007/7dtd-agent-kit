"""The game's Data/Config XML, optionally with mods' patches applied, cached per process."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import tempfile
from functools import cmp_to_key, lru_cache
from pathlib import Path

from lxml import etree

from . import xmlpatch
from .config import Config, NotConfigured
from .mods import ModError, read_mod_info


def config_dir(cfg: Config) -> Path:
    for key in ("client_dir", "server_dir"):
        v = cfg.paths.get(key)
        if v and (Path(v) / "Data/Config/items.xml").is_file():
            return Path(v) / "Data/Config"
    raise NotConfigured("Neither client_dir nor server_dir has Data/Config. Run setup.")


@lru_cache(maxsize=64)
def _vanilla(path: str, mtime: float):
    return xmlpatch.parse_file(Path(path))


def vanilla_tree(cfg: Config, rel: str):
    p = config_dir(cfg) / rel
    if not p.is_file():
        raise FileNotFoundError(f"The game has no Data/Config/{rel}.")
    return _vanilla(str(p), p.stat().st_mtime)


def patched_tree(cfg: Config, rel: str, mod_dirs: list[Path]) -> tuple[object, list[dict]]:
    """A copy of a vanilla config file with each mod's Config/<rel> applied in order (as the game does)."""
    tree = copy.deepcopy(vanilla_tree(cfg, rel))
    results = []
    for mod in mod_dirs:
        f = mod / "Config" / rel
        if f.is_file():
            run = xmlpatch.PatchRun()
            xmlpatch.apply_root(tree, xmlpatch.parse_file(f).getroot(), f, mod, run)
            results += [r.to_dict() for r in run.results]
    return tree, results


def list_files(cfg: Config) -> list[str]:
    d = config_dir(cfg)
    return sorted(p.relative_to(d).as_posix() for p in d.rglob("*.xml"))


def to_string(el) -> str:
    return etree.tostring(el, encoding="unicode", pretty_print=True).strip()


# The config files the POI scripts read, which mod_config() writes with the active mods applied.
POI_FILES = ("blocks.xml", "shapes.xml", "painting.xml")
# The kit files mod_config()'s output comes from, for analyze._code_key (so relative to sdtdkit/poi). Its manifest
# records their hash, so a kit update that changes how patches apply builds the folder again.
CONFIG_CODE = ("../gamedata.py", "../xmlpatch.py", "../mods.py", "../detect.py")


def mod_config(cfg: Config, game: Path, mods: list[str], unknown: bool = True) -> Path:
    """A folder holding each of POI_FILES that `mods` patch, as the game builds it with them loaded: their patches
    and includes applied in the game's load order, `@modfolder:` resolved to the mod's Name, and conditionals
    evaluated (mod_loaded and mod_version against `mods`, game_version against the installed build). One that can't
    be told offline (gamepref() and the like) applies, or doesn't with `unknown` False. A mod whose
    ModInfo.xml the game refuses (mods.read_mod_info) is left out, as the game skips it. Its
    manifest.json lists the mods by ModInfo Name, every file the build read, whether it met a conditional it couldn't
    tell (`unsure`) and the hash of CONFIG_CODE; the folder
    is rebuilt when one of those files changes, appears or disappears, or when the kit's code does."""
    mods = sorted(mods, key=lambda m: load_order(cfg, game, Path(m)))
    key = "\0".join([str(game), *mods]) + ("" if unknown else "\0\0left out")
    out = cfg.cache_dir / "config" / hashlib.sha1(key.encode()).hexdigest()[:16]
    manifest = out / "manifest.json"
    from .poi.analyze import _code_key
    code = _code_key(CONFIG_CODE)
    try:
        built = json.loads(manifest.read_text())
        if built.get("code") == code and all(xmlpatch.mtime(f) == t for f, t in built["read"].items()):
            return out
    except (OSError, ValueError, KeyError):
        pass
    read: dict[str, int | None] = {}
    names, versions = {}, {}
    for m in list(mods):
        info = Path(m) / "ModInfo.xml"
        read[str(info)] = xmlpatch.mtime(info)
        name, version = _mod_info(Path(m))
        if name is None or name in versions:     # the game skips a mod its loader refuses, and a second with one Name
            mods.remove(m)
            continue
        names[m] = name
        versions[name] = version
    when = xmlpatch.Conditions(versions, lambda: _game_version(game, read) or _logged_version(cfg, game, read), unknown)
    _prune(out.parent)
    out.mkdir(parents=True, exist_ok=True)
    for rel in POI_FILES:
        src = game / "Data/Config" / rel
        read[str(src)] = xmlpatch.mtime(src)
        tree = None
        for m in mods:
            f = Path(m) / "Config" / rel
            read[str(f)] = xmlpatch.mtime(f)
            if not f.is_file():
                continue
            if tree is None:
                tree = xmlpatch.parse_file(src)
            run = xmlpatch.PatchRun(when=when, mod_name=names[m], read=read)
            try:
                root = xmlpatch.read_patch(f, run).getroot()
            except etree.XMLSyntaxError:                             # the game logs it and skips this mod's file
                continue
            xmlpatch.apply_root(tree, root, f, Path(m), run)
        if tree is None:
            (out / rel).unlink(missing_ok=True)                      # the scripts read the game's own
            continue
        xmlpatch.resolve_conditionals(tree, when)
        _write(out / rel, etree.tostring(tree, encoding="utf-8", xml_declaration=True))
    _write(manifest, json.dumps({"mods": {n: m for m, n in names.items()}, "read": read, "code": code,
                                  "unsure": when.unsure}).encode())
    return out


def _prune(root: Path) -> None:
    """Drop the folders built for mod sets with a mod that no longer exists (throwaway mods in temp folders)."""
    for d in root.glob("*/manifest.json"):
        try:
            gone = not all(os.path.isdir(m) for m in json.loads(d.read_text())["mods"].values())
        except (OSError, ValueError, KeyError):
            continue
        if gone:
            shutil.rmtree(d.parent, ignore_errors=True)


def _mod_info(folder: Path) -> tuple[str | None, tuple | None]:
    """A mod's ModInfo Name and Version, or (None, None) when the game refuses its ModInfo.xml and so skips it."""
    try:
        info = read_mod_info(folder)
    except ModError:
        return None, None
    return info["Name"], xmlpatch.parse_version(info["Version"])


def load_order(cfg: Config, game: Path, mod: Path) -> tuple:
    """Where the game loads a mod: its user-data Mods folder, then the install's Mods folder, each sorted by folder
    name (ModManager.LoadMods). Mods kept anywhere else come after them."""
    data = cfg.paths.get("client_data_dir")
    roots = [Path(data) / "Mods" if data else None, game / "Mods"]
    parent = mod.resolve().parent
    rank = next((i for i, r in enumerate(roots) if r is not None and r.resolve() == parent), len(roots))
    return rank, _NAME_KEY(mod.name)


# How the game's Mono orders printable ASCII, ignoring case, hyphens and apostrophes. Any other character sorts
# after them by code point, with no case folding, which keeps the order consistent but only roughly the game's.
_ORDER = {c: i for i, c in enumerate(" !\"#$%&()*,./:;?@[\\]^_`{|}~+<=>0123456789abcdefghijklmnopqrstuvwxyz")}
_ORDER.update({c.upper(): i for c, i in _ORDER.items() if c.isalpha()})
_TIE = "'-"


def _mono_compare(a: str, b: str) -> int:
    """Compares folder names as the game's Array.Sort does: Mono's invariant-culture compare (SimpleCollator.
    CompareInternal), cut down to what printable ASCII needs. Letters compare without case, then the first case difference
    decides with lowercase first. Hyphens and apostrophes only break ties, and only the first place they differ
    counts. A name that runs out first comes first, whatever else differed. Checked against the game's runtime."""
    i = j = 0
    diff, case_seen, tie_set = 0, False, False
    p1 = p2 = -1
    w1 = w2 = 0
    while i < len(a) and j < len(b):
        c1, c2 = a[i], b[j]
        t1, t2 = c1 in _TIE, c2 in _TIE
        if t1:
            if not tie_set and not case_seen:
                p1, w1 = i, _TIE.index(c1) + 1
            i += 1
        if t2:
            if not tie_set and not case_seen:
                p2, w2 = j, _TIE.index(c2) + 1
            j += 1
        if t1 or t2:
            if not tie_set and not case_seen:
                if w1 == w2:
                    p1 = p2 = -1
                    w1 = w2 = 0
                else:
                    tie_set = True
            continue
        r = _ORDER.get(c1, len(_ORDER) + ord(c1)) - _ORDER.get(c2, len(_ORDER) + ord(c2))
        if r:
            return r
        i += 1
        j += 1
        if not case_seen and c1 != c2:
            diff, case_seen = (1 if c1.isupper() else -1), True
    if diff == 0:
        if p1 < 0 <= p2:
            diff = -1
        elif p2 < 0 <= p1:
            diff = 1
        else:
            diff = p1 - p2 or w1 - w2
    if i == len(a):
        return -1 if j < len(b) else diff
    return 1


_NAME_KEY = cmp_to_key(_mono_compare)


def _game_version(game: Path, read: dict) -> tuple | None:
    """The installed build as the game's game_version() gives it, (release type, major, minor, build), from
    Constants.cVersionInformation in its Assembly-CSharp.dll, whose mtime joins the cache inputs."""
    from . import platform_paths
    managed = platform_paths.managed_dir(game)
    dll = managed / "Assembly-CSharp.dll" if managed else None
    if dll is None or not dll.is_file():
        return None
    read[str(dll)] = xmlpatch.mtime(dll)
    return _version_in(str(dll), read[str(dll)])


@lru_cache(maxsize=4)
def _version_in(dll: str, mtime: int | None) -> tuple | None:
    """Reads `new VersionInformation(EGameReleaseType.V, 3, 50, 16)` out of the assembly (ilspycmd, cached per build)."""
    from .config import load
    from .decompile import DecompileError, type_source
    try:
        src = type_source(load(), "Constants", assembly=dll, member="cVersionInformation")["source"]
    except (DecompileError, NotConfigured, OSError):
        return None
    m = re.search(r"EGameReleaseType\.(\w+),\s*(\d+),\s*(\d+),\s*(\d+)", src)
    if not m:
        return None
    return (1 if m[1] == "V" else 0, int(m[2]), int(m[3]), int(m[4]))     # Version(ReleaseType, Major, Minor, Build)


def _logged_version(cfg: Config, game: Path, read: dict) -> tuple | None:
    """The build the newest client log or setup recorded ("V 3.5.0 (b16)" -> (1, 3, 50, 16)), for when ilspycmd
    can't read the assembly; only for the client install, whose logs they are, and only when written after its
    Assembly-CSharp.dll (an update not yet run leaves "can't tell"). The log folder and the config file join the
    cache inputs, so a new log rebuilds."""
    client = cfg.paths.get("client_dir")
    if not client or Path(client).resolve() != game.resolve():
        return None
    from .config import config_path
    from .detect import version_from_logs
    for src in (cfg.paths.get("client_log_dir"), config_path()):
        if src:
            read[str(src)] = xmlpatch.mtime(src)
    from . import platform_paths
    text, log = version_from_logs(cfg.paths.get("client_log_dir"))
    if not text:
        text, log = cfg.client.get("game_version") or "", config_path()
    managed = platform_paths.managed_dir(game)
    built = xmlpatch.mtime(managed / "Assembly-CSharp.dll") if managed else None
    if built is not None and (xmlpatch.mtime(log) or 0) < built:
        return None
    m = re.match(r"(V|Alpha)\s*(\d+)\.(\d+)\.(\d)\s*\(b(\d+)\)", text)
    return (1 if m[1] == "V" else 0, int(m[2]), int(m[3]) * 10 + int(m[4]), int(m[5])) if m else None


def _write(path: Path, data: bytes) -> None:
    """Swap the file in whole, so a script reading it never sees half."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
