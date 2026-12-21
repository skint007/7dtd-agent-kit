"""Shared terrain seam check for Builder.save, poi design and poi edit blend-terrain."""
import numpy as np

# store_electronics_02 keeps the asphalt at -128 and sets the abutting paving to
# MarchingCubes.DensityTerrainHi. With DensityAir (127) there, the mesh dips away.
EDGE_DENSITY = -100


def ground_layer(yoffset, height):
    """The top ground cell is one below the walking level. Parts may have no ground."""
    try:
        walk = -float(yoffset)
    except (TypeError, ValueError):
        return None
    return int(walk) - 1 if walk.is_integer() and 0 < walk < height else None


def unblended(blocks, density, names, inside, game, y, water=None):
    """Return exposed, default-density paving at grade, including corners of the terrain mesh."""
    if y is None:
        return []
    ground = blocks[:, y, :]
    ids = ground & 0xffff
    above = blocks[:, y + 1, :] & 0xffff
    # A sign, wheel stop or litter can occupy the cell above an otherwise flat surface.
    open_ids = {0}
    for bid in np.unique(above):
        name = names.get(int(bid), "")
        if name == "air" or ":roadPaint" in name or game.props(name).get("Shape") == "ModelEntity":
            open_ids.add(int(bid))
    exposed = np.isin(above, list(open_ids))
    flat = density[:, y + 1, :] == 127
    if water is not None:
        flat &= (water[:, y, :] == 0) & (water[:, y + 1, :] == 0)
    # The terrain side must be outdoors, but the paving side may be indoors: a floor slab under a doorway or a
    # barn's open front meets the yard's terrain too, and left at air density the dirt dips away from the sill
    # (seen in game on two forts' door thresholds).
    paving_flat = flat.copy()
    if inside is not None:
        flat &= ~inside[:, y, :] & ~inside[:, y + 1, :]

    terrain = [i for i, n in names.items() if n.startswith("terr") and game.props(n).get("Shape") == "Terrain"]
    ground_terrain = np.isin(ids, terrain)
    surface = flat & ground_terrain & (density[:, y, :] == -128)
    paving = [i for i, n in names.items() if n.endswith(":cube") or ":cubeTrim" in n]

    def adjacent(mask):
        return np.lib.stride_tricks.sliding_window_view(np.pad(mask, 1), (3, 3)).any(axis=(-2, -1))

    # Either side can be exposed. A post or parking stripe on the asphalt doesn't hide
    # the side of the path, and a wall base can meet open ground.
    paved = paving_flat & np.isin(ids, paving) & ((ground & (1 << 30)) == 0)
    edge = paved & ((exposed & adjacent(surface)) | adjacent(surface & exposed))

    # Where a path reaches the lot boundary, the street beyond it isn't stored in the
    # prefab. Continue the seam across a run of open paving between two terrain cells.
    for side in (np.s_[0, :], np.s_[-1, :], np.s_[:, 0], np.s_[:, -1]):
        street = np.flatnonzero(surface[side])
        path = (paved[side] & exposed[side])
        for left, right in zip(street, street[1:]):
            if right > left + 1 and path[left + 1:right].all():
                edge[side][left + 1:right] = True
    # One paving cell can touch both a level street and a bank. Its density shapes
    # the mesh above and below grade, including a shoulder one layer down.
    slope = ground_terrain & ((density[:, y, :] != -128) | (density[:, y + 1, :] != 127))
    if y > 0:
        lower = np.isin(blocks[:, y - 1, :] & 0xffff, terrain)
        slope |= lower & (np.isin(ids, list(open_ids)) | (density[:, y - 1, :] != -128))
    edge &= (density[:, y, :] == 127) & ~adjacent(slope)
    return [(int(x), y, int(z)) for z, x in np.argwhere(edge)]


def blend(blocks, density, names, inside, game, y, water=None):
    cells = unblended(blocks, density, names, inside, game, y, water)
    for x, y, z in cells:
        density[z, y, x] = EDGE_DENSITY
    return len(cells)


if __name__ == "__main__":
    import sys
    import xml.etree.ElementTree as ET
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I
    from poi_edit import Edit

    src, out = sys.argv[1:]
    edit = Edit(src)
    p = edit.prefab
    prop = ET.fromstring(edit.xml).find("property[@name='YOffset']")
    y = ground_layer(prop.get("value") if prop is not None else None, p.sy)
    if y is None:
        sys.exit("Need a negative YOffset with a walking layer inside the prefab to locate ground level.")
    count = blend(p.blocks, p.density, edit.names, edit.inside, edit.game, y, p.water)
    # Keep every other byte, including legacy block encodings and opaque tile entities.
    data = bytearray(p.raw)
    data[p.density_offset:p.density_offset + p.n] = p.density.tobytes()
    Path(out + ".tts").write_bytes(data)
    print(f"Blended {count} paving cells at y={y}.")
