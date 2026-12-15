"""A pack of POIs side by side: do they look like different buildings from outside?

`poi design` grades one prefab. A pack can pass it POI by POI and still read as one building repeated: the same
grey concrete and the same tan brick on every lot. This compares the outside walls of the pack's POIs with each
other, as a player sees them (the texture each face shows: its paint's, or unpainted, its block's own), and holds
the pack against random packs of vanilla POIs of the same size and themes:

  - how alike two POIs' walls are: the share of wall faces they have in common (catalog.overlap), for every pair
  - how many of the pack's POIs share one finish on a tenth or more of their walls

Every bare-concrete texture counts as one look: walls in paint 2, 76 and 162 read as the same grey from the street.
Measured on v3.5: random packs of vanilla POIs have a median of 12-35% of their walls in common pair by pair,
depending on size and themes. The first scripted pack of 15 had 59% (random vanilla packs of its size and themes:
20%, 99 in 100 under 29%), and all 15 had bare concrete on a tenth or more of their walls.
"""
from __future__ import annotations

import random
import statistics
from collections import Counter
from pathlib import Path

from ..config import Config
from .analyze import PrefabError, _gamedata, find, xml_props

SHARED = 0.10          # a finish counts as one a POI is built in when it covers this share of its walls
SAMPLES = 1000         # random vanilla packs drawn for the baseline (ten past the 99th percentile)
# Findings fire past the 99th percentile of the random vanilla packs and, for pack-looks-alike, over 35% in
# common. Vanilla families built as a set share a look on purpose: house_old_* (23%), apartments_* (31%) and
# farm_* (33%) are past their p99 but under the floor. At these lines army_* (41%, rust black throughout) is the
# one vanilla family of nine flagged; the first scripted pack (59%) is flagged on both.
OVER_PCT = 99
ALIKE_FLOOR = 0.35


def _bases(cfg: Config, names: list[str]) -> list[Path]:
    out = []
    for n in names:
        p = Path(n).expanduser()
        if p.is_dir():
            found = sorted(p.rglob("*.tts"))
            if not found:
                raise PrefabError(f"No prefabs (*.tts) under {p}")
            out += [find(cfg, str(f)) for f in found]      # find() brings in the blocks of the mod each one is in
        else:
            out.append(find(cfg, n))
    seen, unique = set(), []
    for b in out:
        if b.resolve() not in seen:
            seen.add(b.resolve())
            unique.append(b)
    return unique


def _theme(base: Path) -> str:
    from . import catalog
    tags = {t.strip().lower() for t in xml_props(base).get("Tags", "").split(",")}
    return next((t for t in catalog.THEMES if t in tags), "all")


def _shared(looks: list[dict]) -> tuple[str | None, int]:
    """The finish the most POIs are built in (a tenth of their walls or more), and how many."""
    c = Counter(k for lk in looks for k, v in lk.items() if v >= SHARED)
    return c.most_common(1)[0] if c else (None, 0)


def _pairs(looks: list[dict]) -> list[float]:
    from . import catalog
    return [catalog.overlap(a, b) for i, a in enumerate(looks) for b in looks[i + 1:]]


def _pct(values: list, q: float):
    v = sorted(values)
    return v[min(len(v) - 1, int(round(q / 100 * (len(v) - 1))))] if v else None


def compare(cfg: Config, names: list[str]) -> dict:
    """The outside of every POI in a pack, side by side, with what makes the pack look alike."""
    from . import catalog
    bases = _bases(cfg, names)
    data = catalog.vanilla(cfg)
    paints = data.get("paints", {})
    geo, gd, names_ = catalog.load_shapes(), None, None
    pois, skipped = [], []
    for base in sorted(bases, key=lambda b: (b.name, str(b))):     # the same pack reads the same in any order
        find(cfg, str(base))                              # this prefab's mod, so its own blocks are known
        if _gamedata(cfg) is not gd:
            gd = _gamedata(cfg)
            names_ = catalog.Names(gd, geo)
        sc = catalog.Scan(base, names_)
        s = catalog._scheme(sc, sc.roles(), base.name, min_faces=catalog.MIN_WALL_FACES)
        if not s:
            skipped.append(base.name)
            continue
        pois.append(dict(s, theme=_theme(base)))
    if len(pois) < 2:
        raise PrefabError(f"A pack needs two or more POIs with outside walls to compare; found {len(pois)}"
                          + (f" (no outside walls to speak of: {', '.join(skipped)})" if skipped else ""))
    looks = [p["look"] for p in pois]
    pairs = _pairs(looks)

    # vanilla: random packs drawn theme for theme like this one, no vanilla POI twice in a pack
    def pool_of(theme):
        return [(r["poi"], catalog.look(r)) for r in data["themes"].get(theme, {}).get("schemes", [])]
    every = pool_of("all")
    if len(pois) > len(every):
        raise PrefabError(f"A pack of {len(pois)} is larger than vanilla ({len(every)} POIs with outside walls) to draw from")
    pools, need = {}, Counter(p["theme"] for p in pois)
    for t, n in need.items():
        pool = pool_of(t)
        # a theme with fewer vanilla POIs than the pack has of it (27 oldwest) is drawn from all of vanilla, so
        # every random pack is a whole one
        pools[t] = pool if len(pool) >= max(n, 3) else every
    rng = random.Random(len(pois))                        # one baseline per pack size, whatever the files are called
    medians, sharing = [], []
    order = sorted(pois, key=lambda p: (len(pools[p["theme"]]), p["theme"]))   # smallest pools first; names play no part
    for _ in range(SAMPLES):
        pack, used = [], set()
        for p in order:
            free = [x for x in pools[p["theme"]] if x[0] not in used]
            poi, lk = rng.choice(free or [x for x in every if x[0] not in used])
            used.add(poi)
            pack.append(lk)
        medians.append(statistics.median(_pairs(pack)))
        sharing.append(_shared(pack)[1])
    median_line = _pct(medians, OVER_PCT)
    sharing_line = _pct(sharing, OVER_PCT)

    def name(key):
        return catalog.texture_label(key, paints) if key else None

    findings = []
    median = round(statistics.median(pairs), 3)
    alike = sorted(((catalog.overlap(a["look"], b["look"]), a["poi"], b["poi"])
                    for i, a in enumerate(pois) for b in pois[i + 1:]), reverse=True)
    most_alike = [{"pois": [a, b], "in_common_pct": round(100 * o)} for o, a, b in alike[:12]]
    if median_line is not None and median > max(median_line, ALIKE_FLOOR):
        findings.append(dict(check="pack-looks-alike", severity="warn", pairs=most_alike,
                             message=f"Two POIs of this pack have a median of {round(100 * median)}% of their outside walls "
                                     f"in common. Random packs of {len(pois)} vanilla POIs of the same themes: median "
                                     f"{round(100 * statistics.median(medians))}%, 99 in 100 at or under "
                                     f"{round(100 * median_line)}%. From the street they read as one building repeated. "
                                     "Give each POI its own main and second finish from `7dtd-kit poi schemes <theme>`, "
                                     "starting with the most alike pairs listed."))
    key, n = _shared(looks)
    if sharing_line is not None and n > max(sharing_line, 2):
        who = [p["poi"] for p in pois if p["look"].get(key, 0) >= SHARED]
        findings.append(dict(check="pack-shared-finish", severity="warn", finish=name(key), pois=who,
                             message=f"{n} of the {len(pois)} POIs have {name(key)} on a tenth or more of their outside "
                                     f"walls. Random packs of vanilla POIs of the same themes: 99 in 100 have at most "
                                     f"{sharing_line} sharing one finish. Keep it on a few and give the rest another one."))
    return {"pois": [{"poi": p["poi"], "theme": p["theme"],
                      "walls": [catalog.finish_label(w, paints) for w in p["walls"][:4]],
                      "base": catalog.finish_label(p["base"], paints), "roof": catalog.finish_label(p["roof"], paints),
                      "bare_concrete_pct": p["bare_concrete_pct"]} for p in pois],
            "skipped": skipped,
            "walls_in_common_pct": {"median": round(100 * median), "max": round(100 * max(pairs)),
                                    "vanilla_median": round(100 * statistics.median(medians)) if medians else None,
                                    "vanilla_p99": round(100 * median_line) if median_line is not None else None},
            "most_alike": most_alike,
            "findings": findings,
            "note": "Compares the outside walls only (body and bottom course): the texture each face shows, its paint's or, "
                    "unpainted, its block's own. "
                    "Floor plans, routes and furnishing are not compared; lay those side by side yourself."}
