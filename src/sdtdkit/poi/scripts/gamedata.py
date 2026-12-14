"""Looks up block and shape definitions (with `Extends` inheritance) from the game's config, plus the blocks that mods
add. Mods come from SDTDKIT_MODS (mod folders, separated by os.pathsep); 7dtd-kit adds the mod a prefab lives in."""
import os
import xml.etree.ElementTree as ET

GAME = os.environ.get("SEVEN_DAYS_TO_DIE") or exit("Set SEVEN_DAYS_TO_DIE to the game folder (7dtd-kit does this for you).")
MODFOLDER = "@modfolder:"


def mod_dirs():
    """The mod folders named in SDTDKIT_MODS that exist, in order."""
    return [p for p in os.environ.get("SDTDKIT_MODS", "").split(os.pathsep) if p and os.path.isdir(p)]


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
            for b in ET.parse(path).getroot().iter("block"):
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
        mod = self.mod_of.get(name)
        if mod is None or MODFOLDER not in model or "?" not in model:
            return None
        path, prefab = model.split(MODFOLDER, 1)[1].split("?", 1)
        return os.path.join(mod, path), prefab
