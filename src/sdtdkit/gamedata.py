"""The game's Data/Config XML, optionally with mods' patches applied, cached per process."""

from __future__ import annotations

import copy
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
