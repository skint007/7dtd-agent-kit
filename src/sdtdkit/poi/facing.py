"""Which way each prop model faces at rotation 0, measured from the game's own POIs.

The game has no shared "front": every model was authored facing its own way. At rotation 0 most props face north
(sinks, TVs, vending machines, couches, chairWood01, office chairs), but toilets, ATMs, oldChair1 and bar stools
face south, fast-food booth benches face east, corner couch pieces have two backs and backless benches have no
front. blocks.xml's `Place` property implies a front for some blocks (the way a player's placement turns them), but
it is missing on many props and only reliable for TowardsPlacerInverted.

So the front of each block is measured from vanilla: for wall props, which side their wall is on; for seats, which
side their table is on; both turned back to rotation 0. Blocks that share a model pool their counts. The result is
written to scripts/fronts.json, which the builder scripts (fronts.py, furnish.py) read without needing the game.

The same survey records what each prop stands on. Some never stand on the floor: a modular closet hangs one cell
up (its garment bag sinks through the floor otherwise), cupboards, pictures and ceiling lights hang higher. Those
go in the table's "off_floor" list.

It also measures the air behind and under each prop, against the real surface of the block there (scripts/surfaces.py):
"flush" lists the props vanilla backs onto a wall that reaches their cell, "rests" those it stands on something that
does, so a half-thick wall or a bottom half block there leaves them hanging in the air.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from ..config import Config
from .analyze import MODS, PrefabError, _game, _gamedata, vanilla_only

SCRIPTS = Path(__file__).resolve().parent / "scripts"
FRONTS = SCRIPTS / "fronts.json"
SIDES = ("south", "west", "north", "east")          # rotation r turns side i into side (i + r) % 4
STEP = {"south": (0, -1), "west": (-1, 0), "north": (0, 1), "east": (1, 0)}
# blocks.xml Place -> the side a block faces at rotation 0 (BlockPlacementTowardsPlacer*: the rotation a player
# standing on that side gets)
PLACE_FRONT = {"TowardsPlacer": "south", "TowardsPlacerInverted": "north", "TowardsPlacer90": "east"}
SEAT = re.compile(r"(?i)chair|stool|booth|bench")
# round seats: no front to get wrong (vanilla turns them any way; a bar counter beside them is not a wall behind)
SYMMETRIC = re.compile(r"(?i)stool")
NOT_SEAT = re.compile(r"(?i)chairRail|ChairRail|workbench|benchPress|tableSaw|couch|sofa")
TABLE = re.compile(r"(?i)table|desk|^cntCounter|counterTop|bar(?!bed|rel|ricade|Stool)")
# Vehicles: neither measure works. A wall next to a parked car is at its side (kerb, garage wall), so the wall
# rule reads its side as its back (every car came out "front west"), and blocks.xml gives every vehicle
# TowardsPlacer, which reads as front south. These fronts are read off renders of each model at rotations 0-3
# (`7dtd-kit poi facing <block> --render`, V3.5 b16), keyed by model path; they win over both measures and also
# cover vehicle blocks vanilla never places. None: no clear front in the renders (crushed cars lie flat along x),
# so lookups raise UnknownFront instead of guessing.
RENDERED = {
    "Vehicles/AbandonedVehicles/": "north", "Vehicles/BurntSedan/": "north", "Vehicles/Car/car_black_dmg": "north",
    "Vehicles/FireTruck/": "north", "Vehicles/Forklift/": "north", "Vehicles/FrontCrumpledSedan/": "north",
    "Vehicles/Minivan/": "north", "Vehicles/PickupTruck/": "north", "Vehicles/Policecar/": "north",
    "Vehicles/SUV/": "north", "Vehicles/Sedan/": "north", "Vehicles/Tractor/": "north", "Vehicles/Truck/": "north",
    "Vehicles/bus": "north", "Vehicles/semiFront/": "north",
    "Vehicles/TraderVehicles/": "north",               # the traders' 4x4, gyrocopter, motorcycle, minibike, bicycle
    "Industrial/semiFront": "north",                   # modular semi cabs and their rear-axle chassis
    # Flatbed trailer pieces: the decks look alike end to end, so this one is read off vanilla's assembly too
    # (part_semi_truck: cab rot 0 at the north end, trailer pieces rot 1 behind it; trader_bob agrees at rot 3).
    "Industrial/semiFlatbed": "west",
    "OutdoorDecor/wildWestWagonPrefab": "east",        # the tongue; the loose wagon wheels don't match
    "Vehicles/BackHoe/": "west",                       # the loader bucket; the digging arm is at the back
    "Vehicles/Excavator/": "west", "Vehicles/ExcavatorClaw/": "west",   # the boom, with the cab facing it
    "Vehicles/Crushed_Vehicles/": None,
}


def rendered_front(model: str | None):
    """(True, front) when `model` is in RENDERED, else (False, None)."""
    for key, side in RENDERED.items():
        if model and key in model:
            return True, side
    return False, None


MIN_N, SHARE, STRONG_N, STRONG_SHARE = 8, 0.7, 15, 0.85
OFF_FLOOR_N = 30
OFF_FLOOR_WALL_SHARE = 0.035    # wall/ceiling props (loudspeakers, sconces, clocks): at most 3.5% on walked floor
OFF_FLOOR_COUNTER_SHARE = 0.065 # countertop/tabletop props (sinks, hobs, coffee makers, microwaves): at most 6.5%
SUPPORT_N, SUPPORT_AIR_SHARE = 30, 0.01     # placed this often, and over open air in at most this share (resting props)
# hung fixtures: placed this often, something meeting their top in this share, over open air in this share, and a
# light, lantern or hanging plant by name (tent roofs, rubble ramps and wall decals also have something over them)
HANG_N, HANG_SHARE, HANG_AIR_BELOW = 15, 0.97, 0.6
HANG_NAME = re.compile(r"(?i)hanging|ceiling|chandelier|lantern|fluorescent|lightPanel|recessedLight|signExitLight|projector")
SEAT_SHARE = 0.6        # swivel chairs are often turned a little; the table still wins by far


def opposite(side: str) -> str:
    return SIDES[(SIDES.index(side) + 2) % 4]


# --- survey -----------------------------------------------------------------------------------------

_cfg = None


def _init(cfg):
    global _cfg
    _cfg = cfg
    MODS.set("")                    # measure vanilla with the game's own config


RECORDS = ("wall", "table", "walls", "under", "over", "back", "foot")
MEETS_N, MEETS_SHARE = 20, 0.97
STANDS_SHARE = 0.9              # bags and piles hover over a plate now and then in vanilla
FEW_N = 10                      # a prop placed this often with never a gap counts too
# the wall controls furnish.gated_door places: always on a wall, however rarely vanilla uses one
GATE_CONTROL = re.compile(r"^(keyRack|powerSwitch|pushButtonSwitch)")
# built or strung pieces that touch what is under them without standing on it
NOT_STANDING = re.compile(r"^(chain[lL]ink|barbedWire|curtain|miniblind|verticalBlinds|awning|banditWall|banditSupport|tarp|tent|"
                          r"conduit|duct|pipe|modularRope|decoHoist|factoryConveyor|sleeper|infestedSleeper|cntQuest|"
                          r"cntFetchQuest|cntModularCloset|bathroomStall|elevator|bleachers|ironWrought|plantHanging)")
# vanilla backs these onto walls by habit, but they stand (or lie) as well with a gap behind them
STANDS_FREE = re.compile(r"^(couch|sectional|controlPanel|cntModularCloset|chain[lL]ink|barbed|decoServerRack|cntWorkbenchBusted|"
                         r"cntCollapsed|decoWildWest|decoWineBottle|rubble|gore|cntShoesPile|wineBarrel|decoCar|semi|bleachers|"
                         r"cntSemi|cntFrontCrumpled|cntMinivan|forklift|fireHydrant|bunkBed|tarp|tentBio|shippingContainer|"
                         r"planted|theaterSeat|schoolSeat|restaurantBooth|cntBarrel|shootingRange|cntMailBox|signYardSign|"
                         r"cntFootlocker|cntbasket|chairFolding|bathroomStall|decoComputer|pictureDesk|counterMounted|sinkKitchen)")


def meets(c: Counter, share: float = MEETS_SHARE) -> bool:
    """True when vanilla (almost) always has a surface right at the edge of this prop's cell there: behind it, under it."""
    n = c["meets"] + c["short"]
    return n >= MEETS_N and c["meets"] / n >= share or n >= FEW_N and not c["short"]


def stands(foot: Counter, share: float, hung: bool = False) -> bool:
    """True when this prop stands: vanilla sets it down on something in nine of ten upright placements, and in `share` of
    them what is there reaches it. A wall lamp or a cupboard over a counter hangs, whatever is below it: hung, one that
    backs onto the wall and is seldom on a floor or a shelf."""
    n, bare = sum(foot.values()), foot["meets"] + foot["short"]
    if n < MEETS_N or foot["air"] / n > 0.1 or bare / n < 0.5 and (hung or foot["air"] / n > SUPPORT_AIR_SHARE):
        return False
    return meets(foot, share) or not foot["short"] and bool(foot["meets"])


def _over(g, x, y, z) -> str:
    """What is directly over a prop: air, a prop (model), a shape whose underside meets the top of the prop's cell
    (touch) or one that leaves a gap (a plate laid at the top of its cell)."""
    if y + 1 >= g.sy:
        return "edge"
    kind = g.traits(g.name(x, y + 1, z))["kind"]
    if kind in ("air", "model"):
        return kind
    bx = g.shape_box(x, y + 1, z)
    return "touch" if bx is None or bx[0][1] <= 0.05 else "gap"


def _one(base: str) -> dict:
    from .design import _Grid
    from .scripts.fronts import is_not_floor
    try:
        g = _Grid(_cfg, Path(base))
    except Exception:
        return {}
    np = g.np
    import fronts
    import surfaces
    from .design import _WalkView
    view = _WalkView(g)
    faced = fronts.table() if FRONTS.is_file() else ()     # a prop's back is known from the last build
    out = defaultdict(lambda: {k: Counter() for k in RECORDS})
    children_of = defaultdict(list)
    for c, par in g.parent.items():
        children_of[par].append(c)

    def stand(x, y, z):                                    # a cell someone can stand in (same floor test as design.py)
        return g.inb(x, y, z) and g.passable(x, y, z) and g.passable(x, y + 1, z) and g.solid(x, y - 1, z)

    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        n = g.name_id(int(g.type[z, y, x]))
        t = g.traits(n)
        if t["kind"] != "model" or t["door"] or t["stair"] or t["ladder"]:
            continue
        rec = out[n]
        gap = 0                                            # empty cells under it, then what it rests on or hangs over
        while y - 1 - gap >= 0 and g.traits(g.name(x, y - 1 - gap, z))["kind"] == "air":
            gap += 1
        if y - 1 - gap >= 0:
            under_n = g.name(x, y - 1 - gap, z)
            ukind = g.traits(under_n)["kind"]
            if gap == 0 and ukind in ("solid", "terrain"):
                # distinguish the walked floor from a counter, cabinet or ledge; check the whole footprint's perimeter
                # so wide multi-block ground props (trailers, vehicles, beds) aren't blocked by their own child cells
                foot = [(x, y, z)] + [c for c in children_of.get((x, y, z), ()) if c[1] == y]
                foot_set = set(foot)
                perim = {(cx + dx, y, cz + dz) for cx, _, cz in foot for dx, dz in STEP.values()} - foot_set
                on_floor = (all(not is_not_floor(g.name(cx, y - 1, cz)) for cx, _, cz in foot)
                            and any(stand(px, y, pz) for px, _, pz in perim)
                            and not any(stand(px, y - 1, pz) for px, _, pz in perim))
                ukind = "floor" if on_floor else "counter"
            rec["under"][f"{min(gap, 4)}:{ukind}"] += 1
        else:
            rec["under"]["4:air"] += 1
        if (x, y, z) not in g.parent:
            rec["over"][f"{'air' if gap else 'rest'}/{_over(g, x, y, z)}"] += 1
        r = int(g.rot[z, y, x])
        if (x, y, z) not in g.parent:
            for k, gap in (("back", surfaces.back_gap(view, x, y, z, n, r) if n in faced and r < 4 else None),
                           ("foot", surfaces.under_gap(view, x, y, z, n, r) if r < 4 or 24 <= r < 28 else None)):
                if gap and gap.recess < 1:                 # a surface there, at its cell's edge or short of it
                    rec[k]["short" if gap.short else "meets"] += 1
                elif gap and k == "foot":
                    rec[k]["prop" if g.traits(g.name(x, y - 1, z))["kind"] == "model" else "air"] += 1
        if r > 3:
            continue
        walls = [i for i, s in enumerate(SIDES) if g.solid(x + STEP[s][0], y, z + STEP[s][1])]
        rec["walls"][len(walls)] += 1
        if len(walls) == 1:
            rec["wall"][SIDES[(walls[0] - r) % 4]] += 1
        if SEAT.search(n) and not NOT_SEAT.search(n):
            tables = [i for i, s in enumerate(SIDES) if TABLE.search(g.name(x + STEP[s][0], y, z + STEP[s][1]) or "")]
            if len(tables) == 1:
                rec["table"][SIDES[(tables[0] - r) % 4]] += 1
    return {k: {kk: dict(vv) for kk, vv in v.items()} for k, v in out.items()}


def survey(cfg: Config, workers: int | None = None) -> dict:
    """Raw counts per block name over every vanilla POI (a few seconds with a process pool)."""
    from multiprocessing import Pool
    poi = _game(cfg) / "Data/Prefabs/POIs"
    bases = [str(p.with_suffix("")) for p in sorted(poi.glob("*.tts"))]
    if not bases:
        raise PrefabError(f"No vanilla prefabs under {poi}")
    _gamedata(cfg)
    tot = defaultdict(lambda: {k: Counter() for k in RECORDS})
    with Pool(workers, initializer=_init, initargs=(cfg,)) as pool:
        for d in pool.imap_unordered(_one, bases, chunksize=4):
            for n, rec in d.items():
                for k, v in rec.items():
                    tot[n][k].update({int(a) if k == "walls" else a: b for a, b in v.items()})
    return {"prefabs": len(bases), "blocks": tot}


# --- verdicts ---------------------------------------------------------------------------------------

def _top(c: Counter):
    n = sum(c.values())
    if not n:
        return None, 0, 0.0
    side, k = max(c.items(), key=lambda kv: (kv[1], kv[0]))
    return side, n, k / n


def _corner(c: Counter):
    """Two adjacent sides that together hold the wall (corner couch pieces)."""
    n = sum(c.values())
    if n < MIN_N:
        return None
    (a, ka), (b, kb) = (sorted(c.items(), key=lambda kv: (-kv[1], kv[0])) + [(None, 0), (None, 0)])[:2]
    if a and b and (SIDES.index(a) - SIDES.index(b)) % 2 and ka / n >= 0.3 and kb / n >= 0.3 and (ka + kb) / n >= 0.8:
        return sorted((a, b), key=SIDES.index)
    return None


def verdict(wall: Counter, table: Counter, place: str | None, seat: bool, symmetric: bool = False) -> dict | None:
    """front: the side the block faces at rotation 0 (None for corners and unsure ones). basis: seat (table side),
    wall (opposite its wall), place (blocks.xml Place only), corner (two backs) or unsure (evidence and Place
    disagree and the evidence isn't strong enough to overrule it)."""
    if symmetric:
        return {"front": None, "basis": "symmetric", "n": sum(wall.values()) + sum(table.values()), "place": place}
    pf = PLACE_FRONT.get(place or "")
    ev = None
    if seat:
        side, n, share = _top(table)
        second = sorted(table.values())[-2] if len(table) > 1 else 0
        if n >= MIN_N and (share >= SHARE or share >= SEAT_SHARE and second <= share * n / 2):
            ev = {"front": side, "basis": "seat", "n": n, "share": round(share, 2)}
    if ev is None:
        side, n, share = _top(wall)
        if n >= MIN_N and share >= SHARE:
            ev = {"front": opposite(side), "basis": "wall", "n": n, "share": round(share, 2)}
        elif _corner(wall):
            return {"front": None, "basis": "corner", "backs": _corner(wall), "n": n, "place": place}
    if ev:
        ev["place"] = place
        if pf is None or pf == ev["front"] or (ev["n"] >= STRONG_N and ev["share"] >= STRONG_SHARE):
            return ev
        return {**ev, "front": None, "basis": "unsure", "evidence_front": ev["front"], "place_front": pf}
    if pf:
        return {"front": pf, "basis": "place", "n": sum(wall.values()), "place": place}
    return None


def off_floor(under: Counter) -> dict | None:
    """The off_floor entry for a prop from what its placements rest on ("<empty cells below>:<kind under those>"):
    n placements, how many on the walked floor, and where it usually is instead. None when vanilla stands it on the
    floor often enough, or places it too rarely to say."""
    n = sum(under.values())
    if n < OFF_FLOOR_N:
        return None
    floor = under.get("0:floor", 0) + under.get("0:solid", 0) + under.get("0:terrain", 0)
    gap, kind = max(under.items(), key=lambda kv: (kv[1], kv[0]))[0].split(":")
    # countertop/tabletop props (usual: on a counter or another prop) show up on floors ~3-6% in ruined vanilla rooms;
    # wall/ceiling fixtures use a tighter cutoff so strip lights and recessed lights laid on walls/steps don't trip it
    limit = OFF_FLOOR_COUNTER_SHARE if (gap == "0" and kind in ("counter", "model")) else OFF_FLOOR_WALL_SHARE
    if floor / n > limit:
        return None
    what = "another prop" if kind == "model" else "a counter or ledge" if kind == "counter" else "the floor"
    gap += " or more" if gap == "4" else ""                # gaps are counted up to four cells
    return {"n": n, "floor": floor, "usual": f"on {what}" if gap == "0" else f"{gap} above {what}"}


def hangs(over: Counter) -> bool:
    """True when vanilla almost always hangs this prop from something that meets the top of its cell (ceiling lights,
    pendant and industrial lamps, lantern 4, hanging ferns), so one with air or a gap over it hangs from nothing."""
    n = sum(over.values())
    if n < HANG_N:
        return False
    held = sum(v for k, v in over.items() if k.split("/")[1] in ("touch", "model"))
    below = sum(v for k, v in over.items() if k.startswith("air/"))
    return held / n >= HANG_SHARE and below / n >= HANG_AIR_BELOW


def needs_support(under: Counter) -> bool:
    """True when vanilla almost always rests this prop on a solid/counter/model block directly below it (standing
    lanterns, countertop appliances, control panel tops, shelf props — never hung on walls or ceilings)."""
    n = sum(under.values())
    if n < SUPPORT_N:
        return False
    in_air = sum(v for k, v in under.items() if not k.startswith("0:"))
    return in_air / n <= SUPPORT_AIR_SHARE


# Sibling appliance families whose rare variants (e.g. Ver1Open, cntCashRegister, decoLaptopScreen2) use distinct
# model prefabs placed < OFF_FLOOR_N times in vanilla, so they inherit their family's pooled floor statistics.
OFF_FLOOR_FAMILIES = (
    ("cntMicrowave", "cntMicrowaveRandomLootHelper"),
    ("cntCashRegister", "cntCashRegisterRandomLootHelper"),
    ("decoLaptop", "decoLaptop"),
    ("decoComputerMonitor", "decoComputerMonitorKeyboardMouse"),
    ("cntCoffeeMaker", "cntCoffeeMaker"),
    ("cntChemPile", "cntChemPileSmall"),
    ("cntgasRange", "cntgasRangeGrey"),
    ("controlPanelTop", "controlPanelTop01"),
    ("umbrellaTable", "umbrellaTableUpRed"),
)


@vanilla_only()
def build(cfg: Config, out: Path = FRONTS) -> dict:
    """Measure vanilla and write the fronts table the builder scripts read."""
    gd = _gamedata(cfg)
    s = survey(cfg)
    raw = s["blocks"]
    # blocks drawn with the same model face the same way: pool their counts
    model_of = {n: gd.props(n).get("Model") or n for n in raw}
    pooled = defaultdict(lambda: {"wall": Counter(), "table": Counter(), "under": Counter(), "over": Counter()})
    placed_as = {n: (p.get("Model"), p.get("ModelOffset")) for n in gd.blocks      # an Offset variant is its own
                 for p in [gd.props(n)] if p.get("Shape") == "ModelEntity"}
    gaps = defaultdict(lambda: {"back": Counter(), "foot": Counter()})
    for n, rec in raw.items():
        for k in pooled[model_of[n]]:
            pooled[model_of[n]][k].update(rec[k])
        for k in ("back", "foot") if n in placed_as else ():
            gaps[placed_as[n]][k].update(rec[k])
    flush = [n for n in sorted(gd.blocks) if GATE_CONTROL.match(n) and n in placed_as
             or placed_as.get(n) in gaps and meets(gaps[placed_as[n]]["back"]) and not STANDS_FREE.match(n)]
    backed = set(flush)
    rests, rests_loosely = ([n for n in sorted(gd.blocks) if placed_as.get(n) in gaps and not NOT_STANDING.match(n)
                             and stands(gaps[placed_as[n]]["foot"], share, n in backed)] for share in (MEETS_SHARE, STANDS_SHARE))
    rests_loosely = sorted(set(rests_loosely) - set(rests))
    from .scripts.fronts import FLOAT_EXEMPT
    lifted, supported, hung = {}, [], []
    for n in sorted(gd.blocks):     # a block placed too rarely to say, or never (a colour of a closet), goes by the
        p = gd.props(n)
        if p.get("Shape") != "ModelEntity" or p.get("Class") == "Sleeper":
            continue
        own = Counter(raw.get(n, {}).get("under", {}))                                # others drawn with its model
        m = p.get("Model") or n
        is_vehicle = rendered_front(p.get("Model"))[0]
        own_n = sum(own.values())
        if not is_vehicle:
            mine = own_n >= OFF_FLOOR_N or m not in pooled
            v = off_floor(own if mine else pooled[m]["under"])
            if v is None and mine and m in pooled:
                # colour variants of one model (cntgasRangeBlack/Grey/White): pool when own isn't clearly floor-standing
                own_fl = own.get("0:floor", 0) + own.get("0:solid", 0) + own.get("0:terrain", 0)
                if own_fl / max(1, own_n) <= 0.15:
                    pv = off_floor(pooled[m]["under"])
                    if pv:
                        v, mine = pv, False
            if v is None and (own_n < OFF_FLOOR_N and (m not in pooled or sum(pooled[m]["under"].values()) < OFF_FLOOR_N)):
                for prefix, rep in OFF_FLOOR_FAMILIES:
                    if n.startswith(prefix) and not n.endswith("_Player") and rep in model_of:
                        pv = off_floor(pooled[model_of[rep]]["under"])
                        if pv:
                            v, mine = pv, False
                        break
            if v:
                lifted[n] = v if mine else dict(v, pooled=True)    # figures of every block drawn with its model
        if not FLOAT_EXEMPT.match(n):
            sup_src = own if (own_n >= SUPPORT_N or m not in pooled) else pooled[m]["under"]
            sup = needs_support(sup_src)
            if not sup and own_n < SUPPORT_N and (m not in pooled or sum(pooled[m]["under"].values()) < SUPPORT_N):
                for prefix, rep in OFF_FLOOR_FAMILIES:
                    if n.startswith(prefix) and not n.endswith("_Player") and rep in model_of:
                        sup = needs_support(pooled[model_of[rep]]["under"])
                        break
            if sup:
                supported.append(n)
        if HANG_NAME.search(n) and hangs(pooled[m]["over"] if m in pooled else Counter()):
            hung.append(n)
    blocks = {}
    for n in sorted(gd.blocks):     # render-checked models, placed in vanilla or not
        p = gd.props(n)
        known, side = rendered_front(p.get("Model"))
        if not known:
            continue
        rec = raw.get(n, {})
        v = {"front": side, "basis": "render", "n": sum((rec.get("walls") or {}).values()), "place": p.get("Place")}
        if side is None:
            v.update(basis="unsure", why="no clear front in renders")
        blocks[n] = {k: x for k, x in v.items() if x is not None}
    for n in sorted(raw):           # blocks vanilla never places: fronts.py reads their Place from blocks.xml
        if n in blocks or not raw[n]["walls"]:      # or only at rotations over 3, which say nothing about a front
            continue
        p = gd.props(n)
        rec = raw[n]
        args = (p.get("Place"), bool(SEAT.search(n) and not NOT_SEAT.search(n)), bool(SYMMETRIC.search(n)))
        v = verdict(Counter(rec["wall"]), Counter(rec["table"]), *args)
        src = rec
        if (not v or v["basis"] in ("unsure", "place")) and model_of[n] in pooled:
            pv = verdict(Counter(pooled[model_of[n]]["wall"]), Counter(pooled[model_of[n]]["table"]), *args)
            if pv and pv["basis"] not in ("unsure", "place"):
                v, src = pv, None
        if not v or v["basis"] == "place" and not v["n"]:
            continue
        placed = sum(rec["walls"].values())
        v["hug"] = round(1 - rec["walls"].get(0, 0) / placed, 2) if placed else None   # share placed touching a wall
        if src is None:
            v["pooled"] = True      # decided by other blocks drawn with the same model
        blocks[n] = {k: x for k, x in v.items() if x is not None}
    data = {"about": "Front of each prop at rotation 0, measured on vanilla POIs by sdtdkit.poi.facing; rotation r "
                     "turns south->west->north->east. Rebuild: 7dtd-kit poi facing --rebuild",
            "game": _game(cfg).name, "prefabs": s["prefabs"]}
    lines = lambda d: ",\n".join(f"{json.dumps(k)}:{json.dumps(v, separators=(',', ':'), sort_keys=True)}" for k, v in sorted(d.items()))
    head = json.dumps(data, separators=(",", ":"))[:-1]
    # one block per line: diffs stay readable. off_floor: props vanilla (almost) never stands on the floor;
    # needs_support: props vanilla almost always rests on something directly below (never hung in air); flush / rests:
    # props whose wall / floor reaches their cell in vanilla (rests_loosely: in nine of ten placements)
    sup_lines = ",\n".join(json.dumps(k) for k in supported)
    out.write_text(head + ',"off_floor":{\n' + lines(lifted) + '\n},"needs_support":[\n' + sup_lines
                   + '\n],"hangs":[\n' + ",\n".join(json.dumps(k) for k in hung)
                   + '\n],"flush":[\n' + ",\n".join(json.dumps(k) for k in flush)
                   + '\n],"rests":[\n' + ",\n".join(json.dumps(k) for k in rests)
                   + '\n],"rests_loosely":[\n' + ",\n".join(json.dumps(k) for k in rests_loosely)
                   + '\n],"blocks":{\n' + lines(blocks) + "\n}}\n")
    return {"ok": True, "written": str(out), "prefabs": s["prefabs"], "blocks": len(blocks), "off_floor": len(lifted),
            "needs_support": len(supported), "hangs": len(hung),
            "flush": len(flush), "rests": len(rests), "rests_loosely": len(rests_loosely), "by_basis": dict(Counter(v["basis"] for v in blocks.values()))}


# --- lookups ----------------------------------------------------------------------------------------

def table(path: Path = FRONTS) -> dict:
    if not path.is_file():
        raise PrefabError(f"No fronts table at {path}; run: 7dtd-kit poi facing --rebuild")
    return json.loads(path.read_text())["blocks"]


def report(cfg: Config, name: str, render_png: str | None = None) -> dict:
    """A block's front at rotation 0, the evidence, and the rotation for each facing / back-to-wall side."""
    gd = _gamedata(cfg)
    if not gd.exists(name):
        raise PrefabError(f"Unknown block {name!r}")
    from .scripts.fronts import PLACE_FRONT
    place = gd.props(name).get("Place")
    v = table().get(name) or (dict(front=PLACE_FRONT[place], basis="place", n=0) if place in PLACE_FRONT else None)
    out = {"block": name, "place": place, "model": gd.props(name).get("Model")}
    if not v:
        out.update(front=None, basis="unknown",
                   advice="Vanilla doesn't place it often enough to tell and it has no Place property. Render it "
                          "(--render) and pass the rotation to Builder.put yourself.")
    else:
        out.update(v)
        if v.get("front"):
            out["rotation_to_face"] = {s: (SIDES.index(s) - SIDES.index(v["front"])) % 4 for s in SIDES}
            out["rotation_back_to"] = {s: (SIDES.index(opposite(s)) - SIDES.index(v["front"])) % 4 for s in SIDES}
        elif v["basis"] == "corner":
            b0 = v["backs"]
            out["rotation_backs_to"] = {"+".join(SIDES[(SIDES.index(b) + r) % 4] for b in b0): r for r in range(4)}
        elif v["basis"] == "symmetric":
            out["advice"] = "Round: any rotation looks the same."
        elif v["basis"] == "unsure" and v.get("why"):
            out["advice"] = (f"Rendered at every rotation: {v['why']}. Pick the rotation by eye (--render); "
                             "furnish.face() refuses it.")
        elif v["basis"] == "unsure":
            out["advice"] = ("Vanilla usage and blocks.xml Place disagree. Render it (--render) before trusting either; "
                             "furnish.face() refuses it.")
    if render_png:
        out["render"] = _render_rotations(cfg, name, render_png)
    return out


def _render_rotations(cfg: Config, name: str, png: str) -> dict:
    """The block at rotations 0-3, left to right, seen from the south (camera's back to the south)."""
    import sys
    import tempfile
    from . import render
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    from prefab_builder import Builder
    dim = _gamedata(cfg).multidim(name) or (1, 1, 1)
    gap = max(dim) + 2
    b = Builder(4 * gap + 1, max(4, dim[1] + 2), gap + 2)
    b.fill(0, 0, 0, b.sx - 1, 0, b.sz - 1, "concreteShapes:cube")
    for r in range(4):
        b.put(1 + gap // 2 + gap * r, 1, b.sz // 2, name, r)
    with tempfile.TemporaryDirectory(prefix="facing-") as d:
        base = Path(d) / "facing"
        b.save(str(base))
        res = render(cfg, str(base), png, ["--from", "180", "--pitch", "25", "--size", "1600x500"])
    res["layout"] = "rotations 0, 1, 2, 3 from left to right; the camera stands south, so a block facing south faces you"
    return res
