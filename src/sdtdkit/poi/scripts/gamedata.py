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
from typing import NamedTuple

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


class _Def(NamedTuple):
    """How the game builds one block it registers: the <block> element (the family's, for a shape variant), the variant's
    shape, the definition the Extends named when the game read the element, and the properties that Extends excludes
    (its param1). A family's VariantHelper has neither element, only its first variant as base. `later` is an Extends
    that named no block yet (the game stops there); props() looks it up among the definitions that follow."""
    element: ET.Element | None
    shape: ET.Element | None
    base: "_Def | None"
    skip: frozenset
    later: str | None = None


def _extends(el):
    """(block name, excluded properties) from an element's first Extends (BlocksFromXml.ParseExtendedBlock), or None
    (also for no element)."""
    ext = None if el is None else next((p for p in el.findall("property") if p.get("name") == "Extends"), None)
    if ext is None:
        return None
    return ext.get("value", ""), frozenset(s.strip() for s in (ext.get("param1") or "").split(",") if s.strip())


def _own(el):
    """An element's own named properties except Extends, each keeping its last value ({} for no element)."""
    if el is None:
        return {}
    return {p.get("name"): p.get("value") for p in el.findall("property") if p.get("name") and p.get("name") != "Extends"}


class GameData:
    def __init__(self, mods=None, folder=None):
        """The game's blocks, shapes and paints with `mods` (default: the mods in use) loaded, or as read from the
        config `folder` config_dir() gave."""
        folder = folder or config_dir(mods)
        # the game reads only the root's own <block> and <shape> elements; one a patch nests elsewhere is ignored
        elements = ET.parse(config_file("blocks.xml", folder)).getroot().findall("block")
        self.blocks = {el.get("name"): el for el in elements}      # name -> its last <block> element, family or not
        self.shapes = {s.get("name"): s for s in ET.parse(config_file("shapes.xml", folder)).getroot().findall("shape")}
        self._register(elements)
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

    def _register(self, elements):
        """Fill self._defs (name -> _Def for every block the game registers) and self._families (family -> the shapes
        it has variants for), reading every <block> element in order as BlocksFromXml.CreateBlocks does. A plain block
        registers its name. A family (one with `shapes`) registers family:shape for each shape its filter allows and
        family:VariantHelper (ShapesFromXml.CreateShapeVariants). A name registered again takes the latest definition
        (Block.Init: "found multiple times, overriding"), so a family defined twice keeps the variants of both and a
        plain block keeps its name when a family by that name follows. Each Extends names the block registered under
        that name at that point, so a child read before a parent's redefinition keeps the earlier parent.

        At an Extends that names no registered block the game throws ("Could not find Extends block") and stops reading
        blocks.xml, so self._defs stops there too. self._all carries on as if the game hadn't stopped (a missing base
        counts as none), so props() can still describe the names after that point."""
        self._defs, self._all, self._families = {}, {}, {}
        stopped = False
        by_filter = {}

        def add(name, d, ok):
            nonlocal stopped
            stopped = stopped or not ok
            self._all[name] = d
            if not stopped:
                self._defs[name] = d
            return not stopped

        for el in elements:
            name = el.get("name")
            if "shapes" not in el.attrib:
                add(name, *self._def(el, None))
                continue
            allowed = el.get("shapes").lower()
            if allowed not in by_filter:
                by_filter[allowed] = self._shape_filter(allowed)
            made = self._families.setdefault(name, {})
            first = None
            for shape in by_filter[allowed]:
                d, ok = self._def(el, self.shapes[shape])
                if add(f"{name}:{shape}", d, ok):
                    made[shape] = None
                first = first or d
            if first:       # CreateMaterialHelper: extends this element's first variant
                add(f"{name}:VariantHelper", _Def(None, None, first, frozenset()), True)

    def _def(self, el, shape):
        """(_Def, whether the game builds it) for a plain block, or for `el`'s variant with `shape`, against the blocks
        defined so far. A variant's base is the family's Extends, else the shape's
        (ShapesFromXml.CreateShapeMaterialCombination); it names a block either way. The game throws when that block
        isn't registered, or the block it copies drops from isn't (see _drops_found)."""
        ext = _extends(el) or _extends(shape)
        if ext is None:
            return _Def(el, shape, None, frozenset()), True
        base = self._all.get(ext[0])
        if base is None:
            return _Def(el, shape, None, ext[1], ext[0]), False
        return _Def(el, shape, base, ext[1]), self._drops_found(el, shape)

    def _drops_found(self, el, shape):
        """Whether the block BlocksFromXml.LoadExtendedItemDrops copies drops from is registered. It reads the last
        Extends the block loaded (a shape's over its family's) and throws when that names no block. The game skips
        it for a <dropextendsoff/> on either element, or when a variant's shape has its own <drop>."""
        children = [c.tag for e in (el, shape) if e is not None for c in e]
        if "dropextendsoff" in children or (shape is not None and shape.find("drop") is not None):
            return True
        names = [p.get("value", "") for e in (el, shape) if e is not None
                 for p in e.findall("property") if p.get("name") == "Extends"]
        return not names or names[-1] in self._all

    def _shape_filter(self, allowed):
        """The shape names a family's `shapes` attribute (lowercased) makes variants for: every shape for "all", else
        the shapes whose `tag` equals it, ignoring case (a shape with no tag counts as ""), in shapes.xml order."""
        if allowed == "all":
            return list(self.shapes)
        return [n for n, s in self.shapes.items() if s.get("tag", "").lower() == allowed]

    def exists(self, name):
        """Whether the game registers a block by this name (see _register). A family such as woodShapes is not a block
        itself, only its family:shape variants and family:VariantHelper are. Vanilla prefabs use the helper too."""
        return name in self._defs

    def variant_shapes(self, family):
        """The shape names the game makes a `family:shape` block for, across every definition of `family`, in the
        order it registers them. Empty for a name never defined as a family."""
        return self._families.get(family, {}).keys()

    def _build(self, d, _seen=()):
        """Properties of a _Def as the game builds them: the base's (less those its Extends' param1 excludes),
        then the element's own, then the shape's."""
        props = {}
        base = d.base
        if base is None and d.later and d.later not in _seen:      # such names can extend each other in a loop
            base, _seen = self._lookup(d.later), (*_seen, d.later)
        if base is not None:
            props = {k: v for k, v in self._build(base, _seen).items() if k not in d.skip}
        for el in (d.element, d.shape):
            props.update(_own(el))
        return props

    def _props(self, table, name):
        """A shape's properties (`table` self.shapes) as a family without Extends gives them to its variants: the
        block the shape's Extends names, then the shape's own. Scripts read a shape's model and size this way. With
        self.blocks, an element's own properties."""
        el = table.get(name)
        ext = _extends(el) if table is self.shapes else None
        if ext is None:
            return _own(el)
        return self._build(_Def(None, el, None, ext[1], ext[0]))

    def props(self, name):
        """A block's properties as the game registers it, or for a name it doesn't, as _lookup builds it."""
        return self._build(self._lookup(name))

    def _lookup(self, name):
        """The _Def for a name: the game's, else as the game would have gone on past a missing Extends (self._all).
        A name it never registers (a family, a variant its filter leaves out or whose family is missing) is built from
        what is defined under it, or its family and shape, so a stale name in a prefab still gets its family's texture
        and its shape's size."""
        d = self._defs.get(name) or self._all.get(name)
        if d is None:
            family, colon, shape = name.partition(":")
            el, shape_el = self.blocks.get(name), None
            if el is None and colon:
                el, shape_el = self.blocks.get(family), self.shapes.get(shape)
            ext = _extends(el) or _extends(shape_el)
            d = _Def(el, shape_el, None, ext[1], ext[0]) if ext else _Def(el, shape_el, None, frozenset())
        return d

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
