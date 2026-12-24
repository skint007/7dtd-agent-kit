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


class _Meta(NamedTuple):
    """What decides how the game builds from an element: its first Extends as (block name, raw param1)
    (BlocksFromXml.ParseExtendedBlock), the value of its last Extends without a `class` attribute (the one the drop
    copy reads, None when it has none), and whether it has a <dropextendsoff/> or a <drop>."""
    ext: tuple | None
    last: str | None
    dropoff: bool
    drop: bool


NO_META = _Meta(None, None, False, False)


class Stop(NamedTuple):
    """The <block> element the game stops reading blocks.xml at (GameData.blocks_stop): the shape whose variant it
    couldn't build (None for a plain block), the Extends value to blame and the <block> or <shape> it's on, why it
    throws, whether that name is registered further down, and how many <block> elements follow, which the game never
    reads. `reason` is "missing" (the first Extends names no block yet: "Could not find Extends block"), "drops" (the
    last Extends loaded does, which the drop copy reads: a NullReferenceException in Block.CopyDroppedFrom),
    "autoshape" (a block whose name has no ':' extends a family:shape variant or a VariantHelper and inherits its
    AutoShape, so Block.Init splits its name at ':' and throws an IndexOutOfRangeException), or, for a block of class
    CompositeTileEntity, "composite" (no CompositeFeatures) or "features" (a CompositeFeatures with no feature class
    in it), which TileEntityCompositeData.ParseBlock throws an ArgumentException for. `missing` is
    "CompositeFeatures" for those two."""
    element: ET.Element
    shape: str | None
    missing: str
    owner: ET.Element
    reason: str
    defined_later: bool
    later: int


def _meta(el):
    """The _Meta of an element (NO_META for none, or one with no Extends and no drop elements)."""
    if el is None:
        return NO_META
    props = el.findall("property")
    ext = [p for p in props if p.get("name") == "Extends"]
    dropoff = drop = False
    if len(props) < len(el):        # something besides properties
        dropoff, drop = el.find("dropextendsoff") is not None, el.find("drop") is not None
    if not (ext or dropoff or drop):
        return NO_META
    if not ext:
        return _Meta(None, None, dropoff, drop)
    # ParseExtendedBlock takes the first property named Extends, class or not. The drop copy reads
    # Properties.Values["Extends"], and DynamicProperties.Parse puts a property with a `class` attribute in Classes
    # instead, so only the others set it.
    plain = [p for p in ext if "class" not in p.attrib]
    last = plain[-1].get("value", "") if plain else None
    return _Meta((ext[0].get("value", ""), ext[0].get("param1")), last, dropoff, drop)


def _skip(param1):
    """The properties an Extends' param1 excludes."""
    return frozenset(s.strip() for s in (param1 or "").split(",") if s.strip())


def _extends(el):
    """(block name, excluded properties) from an element's first Extends, or None (also for no element)."""
    ext = _meta(el).ext
    return ext and (ext[0], _skip(ext[1]))


def _own(el):
    """An element's own named properties except Extends, each keeping its last value ({} for no element)."""
    if el is None:
        return {}
    return {p.get("name"): p.get("value") for p in el.findall("property") if p.get("name") and p.get("name") != "Extends"}


HELPER = object()     # _Family's key for its VariantHelper: no shape name can equal it


class _Family:
    """One <block shapes=...> element and the variants it makes. A family makes a variant for each of thousands of
    shapes, so their _Defs are built only when asked for.

    `order` is the shapes its filter allows, in shapes.xml order, and `index` their positions. `how` is (base,
    excluded properties, Extends naming no block yet, whether the game builds it) for a shape with no Extends or drops
    of its own; `special` holds it for the other shapes. `seen` is how many variants it has made so far (all of them
    once it's read). The game registers the first `upto`: all of them, fewer when one throws, none when it had
    stopped before this element. The helper (shape HELPER) comes last, once every variant is made."""
    __slots__ = ("pos", "el", "order", "index", "how", "special", "seen", "upto", "shapes", "made")

    def __init__(self, pos, el, order, index, how, shapes):
        self.pos, self.el, self.order, self.index, self.how, self.shapes = pos, el, order, index, how, shapes
        self.special, self.made = {}, {}
        self.seen = 0
        self.upto = len(order)

    def has(self, shape, game):
        """Whether this element has made a variant for `shape` (or its VariantHelper); with `game`, one the game
        registers."""
        if shape is HELPER:
            n = len(self.order)
            return n > 0 and self.seen == n and not (game and self.upto < n)
        i = self.index.get(shape)
        return i is not None and i < self.seen and not (game and i >= self.upto)

    def variant(self, shape):
        """The _Def of a variant has() reports. The helper extends the first variant (CreateMaterialHelper)."""
        d = self.made.get(shape)
        if d is None:
            if shape is HELPER:
                d = _Def(None, None, self.variant(self.order[0]), frozenset())
            else:
                base, skip, later, _ = self.special.get(shape, self.how)
                d = _Def(self.el, self.shapes[shape], base, skip, later)
            self.made[shape] = d
        return d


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
        """Read every <block> element in order as BlocksFromXml.CreateBlocks does. A plain block registers its name. A
        family (one with `shapes`) registers family:shape for each shape its filter allows and family:VariantHelper
        (ShapesFromXml.CreateShapeVariants). A name registered again takes the latest definition (Block.Init: "found
        multiple times, overriding"), so a family defined twice keeps the variants of both and a plain block keeps its
        name when a family by that name follows. Each Extends names the block registered under that name at that point,
        so a child read before a parent's redefinition keeps the earlier parent.

        At an Extends that names no registered block the game throws ("Could not find Extends block") and stops reading
        blocks.xml. self._stop is that element's position, and each _Family's `upto` stops there too. The rest is kept
        as if the game had gone on (a missing base counts as none), so props() can still describe the names after it.

        Only positions are kept: self._plain maps a plain block's name to its latest definition and self._older a
        position to the one before it, by the same name. _Defs are built when asked for (_plain_def, _Family.variant):
        making one for each of the ~25k vanilla names up front made every GameData() about twice as slow."""
        self._elements, self._plain, self._older, self._fams, self._built = elements, {}, {}, {}, {}
        self._stop = len(elements)
        # "All" takes every shape, else the shapes whose tag equals the family's shapes= ignoring case (no tag counts
        # as ""), in shapes.xml order
        by_tag, indexes, special_shapes = {}, {}, {}
        for n, sh in self.shapes.items():
            by_tag.setdefault(sh.get("tag", "").lower(), []).append(n)
            if (m := _meta(sh)) is not NO_META:
                special_shapes[n] = m
        by_tag["all"] = list(self.shapes)
        for pos, el in enumerate(elements):
            name, fm = el.get("name"), _meta(el)
            stopped = self._stop < len(elements)
            if "shapes" not in el.attrib:
                if not stopped and not self._ok(fm, NO_META):
                    self._stop = pos
                if name in self._plain:
                    self._older[pos] = self._plain[name]
                self._plain[name] = pos
                continue
            allowed = el.get("shapes").lower()
            order = by_tag.get(allowed, [])
            if allowed not in indexes:
                indexes[allowed] = {n: i for i, n in enumerate(order)}
            index = indexes[allowed]
            name = f"{name}"        # the game names a nameless family's variants "None:..." too
            fam = _Family(pos, el, order, index, (*self._base(fm, NO_META), self._ok(fm, NO_META)), self.shapes)
            self._fams.setdefault(name, []).append(fam)
            # Shapes with Extends or drops of their own are worked out one by one, in order, each seeing the variants
            # made before it. So is every shape when the family's own Extends may name one of its variants.
            mine = name + ":"
            if any(r is not None and r.startswith(mine) for r in (fm.ext and fm.ext[0], fm.last)):
                todo = order
            else:
                todo = [n for n in special_shapes if n in index]
            for n in todo:
                fam.seen = index[n]
                m = special_shapes.get(n, NO_META)
                fam.special[n] = (*self._base(fm, m), self._ok(fm, m))
            fam.seen = len(order)
            if stopped:
                fam.upto = 0
            else:               # the game stops at the first variant it can't build
                fails = [index[n] for n, h in fam.special.items() if not h[3]]
                if not fam.how[3]:
                    fails.append(next((i for i, n in enumerate(order) if n not in fam.special), len(order)))
                fam.upto = min(fails, default=len(order))
                if fam.upto < len(order):
                    self._stop = pos

    def _where(self, name, game, before=None):
        """Where `name` is registered as of element position `before` (default: everything read so far): (None,
        position) for a plain block, (_Family, shape) for a variant (shape HELPER: the VariantHelper), or None. With
        `game`, only what the game registers; else as if it had gone on. The latest registration by that name wins."""
        end = len(self._elements) if before is None else before
        limit = min(end, self._stop) if game else end
        p = self._plain.get(name)
        while p is not None and p >= limit:
            p = self._older.get(p)
        best = None if p is None else (p, None, p)
        at = name.find(":")
        while at >= 0:          # a family's name may have a ':' of its own
            family, shape = name[:at], name[at + 1:]
            for fam in reversed(self._fams.get(family, ())):
                if fam.pos >= end:
                    continue
                if best and fam.pos < best[0]:
                    break
                if shape == "VariantHelper" and fam.has(HELPER, game):  # made after a shape by that name
                    best = fam.pos, fam, HELPER
                elif fam.has(shape, game):
                    best = fam.pos, fam, shape
                else:
                    continue
                break
            at = name.find(":", at + 1)
        return best and best[1:]

    def _find(self, name, game, before=None):
        """The _Def _where() finds, or None."""
        found = self._where(name, game, before)
        if found is None:
            return None
        fam, at = found
        return fam.variant(at) if fam else self._plain_def(at)

    def _plain_def(self, pos):
        """The _Def of the plain block at `pos`, its Extends looked up as the game read it there."""
        d = self._built.get(pos)
        if d is None:
            el = self._elements[pos]
            d = self._built[pos] = _Def(el, None, *self._base(_meta(el), NO_META, pos))
        return d

    def _base(self, fm, sm, before=None):
        """(base, excluded properties, Extends naming no block yet) for an element with _Meta `fm`, as a plain block
        (`sm` NO_META) or a variant with a shape of _Meta `sm`. A variant's base is the family's Extends, else the
        shape's (ShapesFromXml.CreateShapeMaterialCombination); it names a block either way."""
        ext = fm.ext or sm.ext
        if ext is None:
            return None, frozenset(), None
        base = self._find(ext[0], False, before)
        return base, _skip(ext[1]), None if base else ext[0]

    def _ok(self, fm, sm):
        """Whether the game builds it (as for _base, against what's been read so far). It throws when the base isn't
        registered, or when the block BlocksFromXml.LoadExtendedItemDrops copies drops from isn't: the last Extends
        loaded (a shape's over its family's). It skips that copy for a <dropextendsoff/> on either element, or when a
        variant's shape has its own <drop>. With only class Extends, the copy reads the Extends value the base passed
        on, a block the game had already found when it built the base (unless the base had a <dropextendsoff/>, which
        this doesn't follow)."""
        ext = fm.ext or sm.ext
        if ext is None:
            return True
        if self._where(ext[0], False) is None:
            return False
        last = sm.last if sm.last is not None else fm.last
        return (fm.dropoff or sm.dropoff or sm.drop or last is None or last == ext[0]
                or self._where(last, False) is not None)

    def blocks_stop(self):
        """Where the game stops reading blocks.xml, as a Stop, or None when it reads it all: where _register stops, or
        before that at a block that inherits a variant's AutoShape, or a composite block with no features. exists()
        doesn't model those last two."""
        pos = self._stop
        families = {f.pos: f for fams in self._fams.values() for f in fams}
        for p in range(min(pos + 1, len(self._elements))):
            el = self._elements[p]
            if p in families:               # at `pos` too: the variants it made before the one that failed
                fam = families[p]
                for shape in fam.order[:fam.upto]:
                    if fault := self._composite_fault(fam.variant(shape)):
                        return Stop(el, shape, "CompositeFeatures", self.shapes[shape], fault, False,
                                    len(self._elements) - p - 1)
                continue
            if p == pos:
                break
            name, ext = el.get("name") or "", _meta(el).ext
            if not (":" in name or not ext or ":" not in ext[0] or "AutoShape" in _skip(ext[1])
                    or el.find("property[@name='AutoShape']") is not None):
                found = self._where(ext[0], False, p)
                if found and found[0] is not None:         # a family's variant or helper
                    return Stop(el, None, ext[0], el, "autoshape", False, len(self._elements) - p - 1)
            if fault := self._composite_fault(self._plain_def(p)):
                return Stop(el, None, "CompositeFeatures", el, fault, False, len(self._elements) - p - 1)
        if pos >= len(self._elements):
            return None
        el = self._elements[pos]
        shape, fam, mine = None, None, ()
        if "shapes" in el.attrib:
            fam = families[pos]
            shape = fam.order[fam.upto]
            mine = {f"{el.get('name')}:{n}" for n in fam.order[:fam.upto]}    # its own variants made before it
        shape_el = self.shapes[shape] if shape is not None else None
        fm, sm = _meta(el), _meta(shape_el)
        # (name, the element whose Extends it is) for the first Extends, then the drop copy's
        first = (fm.ext[0], el) if fm.ext else (sm.ext[0], shape_el)
        last = (sm.last, shape_el) if sm.last is not None else (fm.last, el)
        missing, owner = next((n for n in (first, last) if n[0] is not None and n[0] not in mine
                               and self._where(n[0], False, pos) is None), first)
        # registered further down: not the element that failed (it may extend itself), nor its own earlier variants
        found = self._where(missing, False)
        later = found is not None and (found[1] > pos if found[0] is None else found[0].pos > pos or (
            found[0] is fam and (found[1] is HELPER or fam.index[found[1]] > fam.upto)))
        return Stop(el, shape, missing, owner, "drops" if missing != first[0] else "missing", later,
                    len(self._elements) - pos - 1)

    def _composite(self, d):
        """(Class, the feature classes in CompositeFeatures or None for no CompositeFeatures) of a _Def. Both are
        inherited like any property (DynamicProperties.CopyFrom): an Extends' param1 can leave out either, or one
        feature as "CompositeFeatures.TEFeatureStorage"."""
        chain = [d]
        while chain[-1].base:
            chain.append(chain[-1].base)
        cls = features = None
        for d in reversed(chain):                   # from the first block down, as each was built
            if "Class" in d.skip:
                cls = None
            if "CompositeFeatures" in d.skip:
                features = None
            elif features:
                features = frozenset(f for f in features if f"CompositeFeatures.{f}" not in d.skip)
            for el in (d.element, d.shape):
                for p in el.iterfind("property") if el is not None else ():
                    if p.get("class") == "CompositeFeatures":
                        features = (features or frozenset()) | {f.get("class") for f in p.iterfind("property[@class]")}
                    elif p.get("name") == "Class" and "class" not in p.attrib:
                        cls = p.get("value")
        return cls, features

    def composite_features(self, name):
        """The tile entity features of a block (TEFeatureStorage, TEFeatureCanvas...), or None without any."""
        return self._composite(self._lookup(name))[1]

    def _composite_fault(self, d):
        """The Stop reason for a block of class CompositeTileEntity with no features, or None."""
        cls, features = self._composite(d)
        # the game takes the name with or without its prefix, and with an assembly after a comma (a mod's own class
        # by that name comes from another one)
        name, _, assembly = (cls or "").partition(",")
        if (features or name.strip() not in ("CompositeTileEntity", "BlockCompositeTileEntity")
                or assembly.split(",")[0].strip() not in ("", "Assembly-CSharp")):
            return None
        return "composite" if features is None else "features"

    def exists(self, name):
        """Whether the game registers a block by this name (see _register). A family such as woodShapes is not a block
        itself, only its family:shape variants and family:VariantHelper are. Vanilla prefabs use the helper too."""
        return self._where(name, True) is not None

    def variant_shapes(self, family):
        """The shape names the game makes a `family:shape` block for, across every definition of `family`, in the
        order it registers them. Empty for a name never defined as a family."""
        made = {}
        for fam in self._fams.get(family, ()):
            made.update(dict.fromkeys(fam.order[:fam.upto]))
        return made.keys()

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
        """The _Def for a name: the game's, else as the game would have gone on past a missing Extends.
        A name it never registers (a family, a variant its filter leaves out or whose family is missing) is built from
        what is defined under it, or its family and shape, so a stale name in a prefab still gets its family's texture
        and its shape's size."""
        d = self._find(name, True) or self._find(name, False)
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
