"""Looks up block and shape definitions (with `Extends` inheritance) from the game's config, plus the blocks that mods
add. Mods come from SDTDKIT_MODS (mod folders, separated by os.pathsep); 7dtd-kit adds the mod a prefab lives in."""
import functools
import os
import sys
import xml.etree.ElementTree as ET

GAME = os.environ.get("SEVEN_DAYS_TO_DIE") or exit("Set SEVEN_DAYS_TO_DIE to the game folder (7dtd-kit does this for you).")
MODFOLDER = "@modfolder:"


def mod_dirs():
    """The mod folders in use that exist, in order: SDTDKIT_MODS when run on its own; inside 7dtd-kit, the current
    call's list (sdtdkit.poi.analyze.MODS), which concurrent calls keep apart."""
    kit = sys.modules.get("sdtdkit.poi.analyze")
    mods = kit.active_mods() if kit else os.environ.get("SDTDKIT_MODS", "")
    return [p for p in mods.split(os.pathsep) if p and os.path.isdir(p)]


def stamp(mods=None, game=None):
    """The game (or `game`) and the mods in use (or `mods`), with each config file (and each file a mod's blocks.xml
    includes) and its mtime, ctime, size and inode: a GameData read before any of them changed, appeared, was renamed,
    replaced (even keeping its mtime) or had its permissions changed is stale. Costs a stat per file once the includes are known."""
    game = game or GAME
    mods = mod_dirs() if mods is None else mods
    out = {}

    def add(f, depth=None):
        try:
            st = os.stat(f)
        except OSError:
            return
        key = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
        out[f] = key
        if depth is not None and depth < 8:          # the includes _patch_blocks follows, joined the same way
            try:
                incs = _includes(f, key)
            except OSError:                          # not cached: a read that fails now may work next call
                incs = ()
            for inc in incs:
                add(inc, depth + 1)

    for f in ("blocks.xml", "shapes.xml"):
        add(os.path.join(game, "Data", "Config", f))
    for m in mods:
        for d, _, fs in os.walk(os.path.join(m, "Config")):
            for f in sorted(fs):
                if f.endswith(".xml"):
                    add(os.path.join(d, f))
        add(os.path.join(m, "Config", "blocks.xml"), 0)
    return (game, *out.items())


@functools.lru_cache(maxsize=1024)
def _includes(path, key):
    """The files `path` pulls in with <include filename=...>, as _patch_blocks finds them. `key` (its mtime, ctime,
    size and inode) only keys the cache, so each version of a file is parsed once."""
    try:
        root = ET.parse(path).getroot()
    except OSError:
        raise                            # a read error isn't cached (lru_cache keeps only results)
    except Exception:                    # content GameData can't parse either: nothing to follow in this version
        return ()
    return tuple(os.path.join(os.path.dirname(path), el.get("filename")) for el in root.iter()
                 if isinstance(el.tag, str) and el.tag.lower() == "include" and el.get("filename"))


def _patch_blocks(path, depth=0):
    """The <block> elements in a mod's patch file and the files it pulls in with <include filename=...> (relative
    to the including file, as the game reads them)."""
    for el in ET.parse(path).getroot().iter():
        if el.tag == "block":
            yield el
        elif el.tag.lower() == "include" and el.get("filename") and depth < 8:   # the game ignores case
            inc = os.path.join(os.path.dirname(path), el.get("filename"))
            if os.path.isfile(inc):
                yield from _patch_blocks(inc, depth + 1)


class GameData:
    def __init__(self, game=GAME, mods=None):
        self.blocks = {b.get("name"): b for b in ET.parse(f"{game}/Data/Config/blocks.xml").getroot().iter("block")}
        self.shapes = {s.get("name"): s for s in ET.parse(f"{game}/Data/Config/shapes.xml").getroot().iter("shape")}
        self.mod_of = {}            # block name -> the mod folder that adds it
        for mod in mod_dirs() if mods is None else mods:
            path = os.path.join(mod, "Config", "blocks.xml")
            if not os.path.isfile(path):
                continue
            # A mod's blocks.xml is a patch file: new blocks sit inside <append> (or <insertAfter> ...) nodes.
            for b in _patch_blocks(path):
                name = b.get("name")
                if name and name not in self.blocks:
                    self.blocks[name] = b
                    self.mod_of[name] = os.path.abspath(mod)

    def exists(self, name):
        if ":" in name:
            base, shape = name.split(":", 1)
            return base in self.blocks and shape in self.shapes
        return name in self.blocks

    def _props(self, table, name, seen=None):
        """Properties of a block or shape, parents first, honouring param1 exclusions on Extends."""
        node = table.get(name)
        if node is None:
            return {}
        props = {}
        own = {}
        parent, skip = None, set()
        for p in node.findall("property"):
            if p.get("name") == "Extends":
                parent = p.get("value")
                skip = {s.strip() for s in (p.get("param1") or "").split(",") if s.strip()}
            elif p.get("name"):
                own[p.get("name")] = p.get("value")
        if parent and parent != name:
            props.update({k: v for k, v in self._props(table, parent).items() if k not in skip})
        props.update(own)
        return props

    def props(self, name):
        if ":" in name:
            base, shape = name.split(":", 1)
            merged = dict(self._props(self.blocks, base))
            merged.update(self._props(self.shapes, shape))
            return merged
        return self._props(self.blocks, name)

    def multidim(self, name):
        dim = self.props(name).get("MultiBlockDim")
        return tuple(int(v) for v in dim.split(",")) if dim else None

    def mod_model(self, name):
        """(bundle file, prefab name) for a mod block whose Model is "#@modfolder:Resources/X.unity3d?prefab",
        or None for vanilla models."""
        model = self.props(name).get("Model") or ""
        n, seen = name, set()                      # @modfolder is the mod of the block that sets Model, not a child's
        while n and n not in seen and n in self.blocks:
            seen.add(n)
            own = {p.get("name"): p.get("value") for p in self.blocks[n].findall("property")}
            if "Model" in own:
                break
            n = own.get("Extends")
        mod = self.mod_of.get(n)
        if mod is None or MODFOLDER not in model or "?" not in model:
            return None
        path, prefab = model.split(MODFOLDER, 1)[1].split("?", 1)
        # the game drops leading slashes after the mod folder; a prefab may be named by its asset path
        return os.path.join(mod, path.lstrip("/\\")), os.path.splitext(os.path.basename(prefab))[0]
