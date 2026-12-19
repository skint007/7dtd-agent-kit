"""Looks up block, shape and paint definitions (with `Extends` inheritance) from the game's config as the game sees it
with the mods in use loaded. Mods come from SDTDKIT_MODS (mod folders, separated by os.pathsep); 7dtd-kit adds the mod
a prefab lives in, and applies their patches to blocks.xml, shapes.xml and painting.xml the way the game does (see
config_dir)."""
import functools
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

GAME = os.environ.get("SEVEN_DAYS_TO_DIE") or exit("Set SEVEN_DAYS_TO_DIE to the game folder (7dtd-kit does this for you).")
FILES = ("blocks.xml", "shapes.xml", "painting.xml")
MODFOLDER = re.compile(r"@modfolder\((.*?)\):/*([^?]*)\?(.*)", re.IGNORECASE)


def mod_dirs():
    """The mod folders in use that exist, in order: SDTDKIT_MODS when run on its own; inside 7dtd-kit, the current
    call's list (sdtdkit.poi.analyze.MODS), which concurrent calls keep apart."""
    kit = sys.modules.get("sdtdkit.poi.analyze")
    mods = kit.active_mods() if kit else os.environ.get("SDTDKIT_MODS", "")
    return [p for p in mods.split(os.pathsep) if p and os.path.isdir(p)]


def config_dir(mods=None):
    """The folder to read FILES from for `mods` (default: the mods in use). With no mods, the game's Data/Config.
    Otherwise 7dtd-kit writes the files the mods patch into its cache (sdtdkit.gamedata.mod_config): in-process it
    is asked directly, a script it runs gets the folder in SDTDKIT_CONFIG, and a script run on its own asks the
    `7dtd-kit` command. config_file() falls back to Data/Config for a file no mod patches."""
    from_env = mods is None
    mods = [m for m in (mod_dirs() if mods is None else mods) if os.path.isdir(m)]
    if not mods:
        return os.path.join(GAME, "Data", "Config")
    kit = sys.modules.get("sdtdkit.poi.analyze")
    if kit:
        return kit.mod_config(GAME, mods)
    if from_env and os.environ.get("SDTDKIT_CONFIG"):
        return os.environ["SDTDKIT_CONFIG"]
    return _ask_kit(GAME, tuple(mods))


def _kit_command():
    """The 7dtd-kit these scripts belong to: their checkout (through uv) or the environment they're installed in,
    else the one on PATH. An older kit on PATH has no `poi config`."""
    here = os.path.dirname(os.path.abspath(__file__))
    while os.path.dirname(here) != here:
        here = os.path.dirname(here)
        if os.path.isfile(os.path.join(here, "pyproject.toml")) and os.path.isdir(os.path.join(here, "src", "sdtdkit")):
            return ["uv", "run", "-q", "--project", here, "7dtd-kit"]
        for exe in (os.path.join(here, "bin", "7dtd-kit"), os.path.join(here, "Scripts", "7dtd-kit.exe")):
            if os.path.isfile(exe):
                return [exe]
    return ["7dtd-kit"]


@functools.lru_cache(maxsize=8)
def _ask_kit(game, mods):
    env = dict(os.environ, SEVEN_DAYS_TO_DIE=game, SDTDKIT_MODS=os.pathsep.join(mods))
    cmd = _kit_command()
    try:
        p = subprocess.run([*cmd, "poi", "config"], capture_output=True, encoding="utf-8", env=env)
    except OSError:
        exit(f"Mods are set (SDTDKIT_MODS), and applying their config patches needs {cmd[0]} to run.")
    if p.returncode != 0:
        exit(f"7dtd-kit poi config failed: {(p.stderr or p.stdout).strip()[-600:]}")
    return json.loads(p.stdout)["dir"]


def config_file(name, folder=None):
    """One of FILES as the game sees it with the mods in use (or the mods `folder` was made for)."""
    folder = folder or config_dir()
    path = os.path.join(folder, name)
    return path if os.path.isfile(path) else os.path.join(GAME, "Data", "Config", name)


@functools.lru_cache(maxsize=4)
def _load(folder, key):
    """GameData for one config folder; `key` (its files' mtimes) only keys the cache, so a rebuilt folder reloads."""
    return GameData(folder=folder)


def current():
    """GameData for the mods in use, kept while their config is unchanged."""
    folder = config_dir()
    return _load(folder, tuple(os.stat(config_file(f, folder)).st_mtime_ns for f in FILES))


class GameData:
    def __init__(self, mods=None, folder=None):
        """The game's blocks, shapes and paints with `mods` (default: the mods in use) loaded, or as read from the
        config `folder` config_dir() gave."""
        folder = folder or config_dir(mods)
        self._pinned = {}           # id(element) -> the parent it extends, where that parent's name is defined again later
        self._variants = {}         # family -> the shapes it has variants for (variant_shapes)
        # the game reads only the root's own <block> and <shape> elements; one a patch nests elsewhere is ignored
        self.blocks = self._table(ET.parse(config_file("blocks.xml", folder)).getroot().findall("block"))
        self.shapes = self._table(ET.parse(config_file("shapes.xml", folder)).getroot().findall("shape"))
        self.paints = {int(p.get("id")): p for p in ET.parse(config_file("painting.xml", folder)).getroot().iter("paint")}
        self.paint_texture = {}     # paint id -> the TextureId it shows
        for pid, p in self.paints.items():
            tid = p.findall("property[@name='TextureId']")       # the game keeps a property's last value
            if tid and str(tid[-1].get("value", "")).strip().isdigit():
                self.paint_texture[pid] = int(tid[-1].get("value"))
        try:                        # ModInfo Name -> mod folder, for "#@modfolder(Name):" models
            with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as f:
                self.mod_paths = json.load(f)["mods"]
        except (OSError, ValueError, KeyError):
            self.mod_paths = {}

    def _table(self, elements):
        """name -> element. A name defined twice keeps its last definition, as the game does ("found multiple times,
        overriding"), but an element read in between keeps the parent it extended then: the game copies a parent's
        properties into the child as it reads it."""
        elements = list(elements)
        names = [e.get("name") for e in elements]
        twice = {n for n in names if names.count(n) > 1} if len(set(names)) < len(names) else set()
        table = {}
        for el in elements:
            ext = next((p.get("value") for p in el.findall("property") if p.get("name") == "Extends"), None)
            if ext in twice and ext in table:
                self._pinned[id(el)] = table[ext]
            table[el.get("name")] = el
        return table

    def exists(self, name):
        """Whether the game registers a block by this name. A family with a `shapes` attribute (woodShapes) is not a
        block itself: the game makes `family:shape` for each shape variant_shapes() allows, plus family:VariantHelper
        when there is at least one (BlocksFromXml.CreateBlocks). Vanilla prefabs use the helper too."""
        block = self.blocks.get(name)
        if block is not None:
            return "shapes" not in block.attrib
        family, _, shape = name.partition(":")
        variants = self.variant_shapes(family)
        return shape in variants or (shape == "VariantHelper" and bool(variants))

    def variant_shapes(self, family):
        """The shape names the game makes a `family:shape` block for (ShapesFromXml.CreateShapeVariants): every shape
        when the family's `shapes` attribute is "All", else the shapes whose `tag` equals it, ignoring case (a shape
        with no tag counts as ""), in shapes.xml order. Empty for anything that isn't a block with that attribute."""
        if family not in self._variants:
            allowed = self.blocks[family].get("shapes") if family in self.blocks else None
            if allowed is None:
                found = ()
            elif allowed.lower() == "all":
                found = self.shapes
            else:
                found = (n for n, s in self.shapes.items() if s.get("tag", "").lower() == allowed.lower())
            self._variants[family] = dict.fromkeys(found).keys()      # ordered, with set-speed lookups
        return self._variants[family]

    def _props(self, table, name, node=None):
        """Properties of a block or shape, parents first, honouring param1 exclusions on Extends."""
        node = table.get(name) if node is None else node
        if node is None:
            return {}
        props = {}
        own = {}
        parent, skip = None, set()
        for p in node.findall("property"):
            if p.get("name") == "Extends":
                if parent is not None:          # the game reads the first Extends (BlocksFromXml.ParseExtendedBlock)
                    continue
                parent = p.get("value")
                skip = {s.strip() for s in (p.get("param1") or "").split(",") if s.strip()}
            elif p.get("name"):
                own[p.get("name")] = p.get("value")
        pinned = self._pinned.get(id(node))
        if parent and (parent != name or pinned is not None):      # Extends its own name: the earlier definition
            inherited = self._props(table, parent, pinned)
            props.update({k: v for k, v in inherited.items() if k not in skip})
        props.update(own)
        return props

    def props(self, name):
        if ":" in name and name not in self.blocks:     # a shape variant, not a block a mod named with a ':'
            base, shape = name.split(":", 1)
            if shape == "VariantHelper":        # the game's helper extends the family's first variant
                shape = next(iter(self.variant_shapes(base)), shape)
            merged = dict(self._props(self.blocks, base))
            merged.update(self._props(self.shapes, shape))
            return merged
        return self._props(self.blocks, name)

    def multidim(self, name):
        dim = self.props(name).get("MultiBlockDim")
        return tuple(int(v) for v in dim.split(",")) if dim else None

    def mod_model(self, name):
        """(bundle file, prefab name) for a mod block whose Model is "#@modfolder(Name):Resources/X.unity3d?prefab"
        (the game writes the mod's Name in when it reads the patch), or None for vanilla models."""
        m = MODFOLDER.search(self.props(name).get("Model") or "")
        mod = m and self.mod_paths.get(m[1])
        if not mod:
            return None
        # the game drops leading slashes after the mod folder; a prefab may be named by its asset path
        return os.path.join(mod, m[2].lstrip("/\\")), os.path.splitext(os.path.basename(m[3]))[0]
