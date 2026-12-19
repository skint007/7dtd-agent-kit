"""The game's Data/Config XML, optionally with mods' patches applied, cached per process."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from lxml import etree

from . import xmlpatch
from .config import Config, NotConfigured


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


def mod_config(cfg: Config, game: Path, mods: list[str]) -> Path:
    """A folder holding each of POI_FILES that `mods` patch, as the game builds it with them loaded: their patches
    and includes applied in the game's load order, `@modfolder:` resolved to the mod's Name, and conditionals
    evaluated (mod_loaded and mod_version against `mods`, game_version against the installed build). Its
    manifest.json lists the mods by ModInfo Name and every file the build read; the folder is rebuilt when one of
    them changes, appears or disappears."""
    mods = sorted(mods, key=lambda m: Path(m).name.casefold())      # the game loads its Mods folder sorted by name
    out = cfg.cache_dir / "config" / hashlib.sha1("\0".join([str(game), *mods]).encode()).hexdigest()[:16]
    manifest = out / "manifest.json"
    try:
        if all(xmlpatch.mtime(f) == t for f, t in json.loads(manifest.read_text())["read"].items()):
            return out
    except (OSError, ValueError, KeyError):
        pass
    read: dict[str, int | None] = {}
    names, versions = {}, {}
    for m in mods:
        info = Path(m) / "ModInfo.xml"
        read[str(info)] = xmlpatch.mtime(info)
        name, version = _mod_info(info)
        names[m] = name or Path(m).name
        if name:                                                     # the game only loads a mod with a Name
            versions[name] = version
    when = xmlpatch.Conditions(versions, lambda: _game_version(cfg))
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
    _write(manifest, json.dumps({"mods": {n: m for m, n in names.items()}, "read": read}).encode())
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


def _mod_info(path: Path) -> tuple[str | None, tuple | None]:
    """ModInfo.xml's Name and Version (V2 or the legacy <ModInfo> layout)."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None, None
    base = root.find("ModInfo") if root.find("ModInfo") is not None else root
    name, ver = base.find("Name"), base.find("Version")
    return (name.get("value") if name is not None else None,
            xmlpatch.parse_version(ver.get("value")) if ver is not None else None)


def _game_version(cfg: Config) -> tuple | None:
    """The installed build as the game's game_version() gives it: (release type, major, minor, build), from the
    newest client log or the version setup recorded ("V 3.5.0 (b16)" -> (1, 3, 50, 16))."""
    from .detect import version_from_logs
    text = version_from_logs(cfg.paths.get("client_log_dir"))[0] or cfg.client.get("game_version") or ""
    m = re.match(r"(V|Alpha)\s*(\d+)\.(\d+)\.(\d)\s*\(b(\d+)\)", text)
    if not m:
        return None
    return (1 if m[1] == "V" else 0, int(m[2]), int(m[3]) * 10 + int(m[4]), int(m[5]))


def _write(path: Path, data: bytes) -> None:
    """Swap the file in whole, so a script reading it never sees half."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
