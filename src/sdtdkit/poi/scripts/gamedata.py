"""Looks up vanilla block and shape definitions (with `Extends` inheritance) from the game's config."""
import os
import xml.etree.ElementTree as ET

GAME = os.environ.get("SEVEN_DAYS_TO_DIE") or exit("Set SEVEN_DAYS_TO_DIE to the game folder (7dtd-kit does this for you).")


class GameData:
    def __init__(self, game=GAME):
        self.blocks = {b.get("name"): b for b in ET.parse(f"{game}/Data/Config/blocks.xml").getroot().iter("block")}
        self.shapes = {s.get("name"): s for s in ET.parse(f"{game}/Data/Config/shapes.xml").getroot().iter("shape")}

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
