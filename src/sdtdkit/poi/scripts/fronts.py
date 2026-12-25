"""Which way a prop faces at each rotation, from fronts.json (measured on vanilla POIs; see sdtdkit.poi.facing).

There is no shared front in 7 Days to Die: at rotation 0 most props face north, but toilets, ATMs, oldChair1 and
bar stools face south, booth benches face east, corner couches have two backs. Never derive a prop's rotation from a
single table; ask this module:

    import fronts
    b.put(x, y, z, "cntToilet03", fronts.rot_back_to("cntToilet03", "east"))     # tank against the east wall
    b.put(x, y, z, "oldChair1Brown", fronts.rot_facing("oldChair1Brown", "north")) # seat toward a table on its north

Sides are "north", "east", "south", "west" (prefab z+ is north, x+ east). Rotation r turns south -> west -> north ->
east. A block the table doesn't know, or marks unsure, raises UnknownFront: render it (7dtd-kit poi facing <block>
--render out.png) and pass the rotation to Builder.put yourself.
"""
import json
import os
import re
from pathlib import Path

SIDES = ("south", "west", "north", "east")
_PATH = Path(os.environ.get("SDTDKIT_FRONTS") or Path(__file__).with_name("fronts.json"))
_DATA = None

# Shared exemptions between design checks, facing table builds and furnish guards:
# - FLOOR_EXEMPT: fixtures vanilla legitimately places at floor level in crawlspaces, windows, fences or gardens.
# - FLOAT_EXEMPT: wall-mounted fixtures, fences, blinds and quest helpers that hang without a block underneath.
FLOOR_EXEMPT = re.compile(r"^(chainlinkFence|curtain|miniblind|verticalBlinds|cobweb|spiderWeb|breakerBox|recessedLight|"
                          r"lightCeiling|lightPanelLED|lightSconce|lightWall|lightPorch|lightIndustrial|ceilingLight|"
                          r"fluorescentLight|trackLight|sign|picture|painting|poster|calendar|wallClock|wallMirror|"
                          r"commercialDistributionBox|pipeSmall|duct|airCondition|trapWindow|plant\w*Potted|spotlight|"
                          r"motion[Ss]ensor)")
FLOAT_EXEMPT = re.compile(r"^(chainlinkFence|curtain|miniblind|verticalBlinds|bathroomStall|cntQuestRandomLootHelper|"
                          r"cntMedicineCabinet|wallMount|controlPanelTop)")
# Shapes/blocks that are furniture, counters, shelves, plates or sills — never a room's walked floor.
# Checked against the shape part (after ':') so material prefixes like corrugatedMetalShapes never false-match.
_NOT_FLOOR_SHAPE = re.compile(r"(?i)counter|table|shelf|bookcase|plate|window|securityGate|cubeHalf|desk|cabinet|cupboard")


def is_not_floor(name):
    """True when `name` is a counter, cabinet, table, shelf, plate, sill or half-block rather than a walked floor."""
    if not name:
        return False
    if name.startswith("cnt"):
        return True
    shape = name.split(":", 1)[1] if ":" in name else name
    return bool(_NOT_FLOOR_SHAPE.search(shape))


class UnknownFront(ValueError):
    pass


def _data():
    global _DATA
    if _DATA is None:
        if not _PATH.is_file():
            raise UnknownFront(f"No fronts table at {_PATH}; run: 7dtd-kit poi facing --rebuild")
        _DATA = json.loads(_PATH.read_text())
    return _DATA


def table():
    return _data()["blocks"]


def off_floor(name):
    """For a prop vanilla (almost) never stands on the floor: {"n": placements, "floor": how many of them on the
    floor, "usual": where it is instead, e.g. "on a counter or ledge" or "1 above the floor"}. None for everything
    else. A modular closet hangs one cell up, cupboards and pictures higher, sinks/hobs/coffee makers/soda fountains
    sit on counters, horn speakers mount on walls."""
    return _data().get("off_floor", {}).get(name)


def needs_support(name):
    """True when vanilla almost always rests this prop on a solid/counter/model block directly underneath it
    (standing lanterns, countertop appliances, control panel tops, shelf props — never hung over open air)."""
    if FLOAT_EXEMPT.match(name):
        return False
    d = _data()
    sup = d.get("_support")
    if sup is None:
        sup = d["_support"] = frozenset(d.get("needs_support", ()))
    return name in sup


def hangs(name):
    """True when vanilla almost always hangs this prop from something meeting the top of its cell (ceiling lights,
    pendant and industrial lamps, lantern 4, hanging ferns): with air or a gap over it, it hangs from nothing."""
    d = _data()
    h = d.get("_hangs")
    if h is None:
        h = d["_hangs"] = frozenset(d.get("hangs", ()))
    return name in h


def _listed(key, name):
    d = _data()
    s = d.get("_" + key)
    if s is None:
        s = d["_" + key] = frozenset(d.get(key, ()))
    return name in s


def flush(name):
    """True when vanilla (almost) always backs this prop onto a wall whose surface reaches the edge of its cell (pictures,
    key racks, wall lamps, lockers, shelves): against the hollow side of a half-thick wall it floats."""
    return _listed("flush", name)


def rests(name):
    """True when vanilla (almost) always stands this prop on a surface that reaches the bottom of its cell: over a bottom
    half block or a plate laid flat it hovers."""
    return _listed("rests", name)


def rests_loosely(name):
    """True for the bags, piles and small things vanilla stands on such a surface in nine of ten placements and leaves
    hovering over a plate or a half block in the rest."""
    return _listed("rests_loosely", name)


# blocks.xml Place -> front at rotation 0, for props vanilla never places (so the table has no entry for them)
PLACE_FRONT = {"TowardsPlacer": "south", "TowardsPlacerInverted": "north", "TowardsPlacer90": "east"}


def info(name):
    """The table entry: front (side faced at rotation 0), basis (seat / wall / render / place / corner / symmetric / unsure),
    vanilla count n and share. Props missing from the table fall back to their blocks.xml Place."""
    v = table().get(name)
    if v is None and os.environ.get("SEVEN_DAYS_TO_DIE"):
        from gamedata import current                # in 7dtd-kit, the install the current config names
        place = current().props(name).get("Place")
        if place in PLACE_FRONT:
            v = {"front": PLACE_FRONT[place], "basis": "place", "n": 0, "place": place}
    return v


def front(name):
    v = info(name)
    if not v or not v.get("front"):
        why = "not measured (rare in vanilla, no Place property)" if not v else f"basis {v['basis']}"
        raise UnknownFront(f"{name}: no known front ({why}). Check it with `7dtd-kit poi facing {name} --render x.png` "
                           f"and put it with an explicit rotation.")
    return v["front"]


def _turn(side, r):
    return SIDES[(SIDES.index(side) + r) % 4]


def rot_facing(name, side):
    """Rotation that makes `name` face `side` (a seat toward its table, a TV toward the room)."""
    if (info(name) or {}).get("basis") == "symmetric":
        return 0
    return (SIDES.index(side) - SIDES.index(front(name))) % 4


def rot_back_to(name, side):
    """Rotation that puts the back of `name` against `side` (a wall there). Corner pieces take a pair of sides."""
    if isinstance(side, (tuple, list, set, frozenset)):
        v = info(name)
        if not v or v.get("basis") != "corner":
            raise UnknownFront(f"{name} is not a corner piece with two backs")
        want = sorted(side, key=SIDES.index)
        for r in range(4):
            if sorted((_turn(b, r) for b in v["backs"]), key=SIDES.index) == want:
                return r
        raise UnknownFront(f"{name}: its backs are adjacent sides; {side} are not")
    return rot_facing(name, SIDES[(SIDES.index(side) + 2) % 4])


def facing_at(name, rot):
    """The side `name` faces at rotation `rot` (0-3), or None when unknown."""
    v = info(name)
    if not v or not v.get("front") or rot > 3:
        return None
    return _turn(v["front"], rot)


def back_at(name, rot):
    f = facing_at(name, rot)
    return SIDES[(SIDES.index(f) + 2) % 4] if f else None
