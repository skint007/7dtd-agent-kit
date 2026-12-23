"""A POI's distant mesh (<name>.mesh): what the game draws in its place from far away. Only the game can build one, from
the meshes its own chunks render, so the agent's hidden client does it in the Prefab Editor (PrefabHelpers.convert).

That simplifies the prefab the editor has loaded and writes the .mesh beside it, so it only ever sees a copy in the
agent client's LocalPrefabs. The one file that comes back is the .mesh."""

from __future__ import annotations

import os
import shutil
import struct
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from ..config import Config
from .analyze import PrefabError, _gamedata, active_mods, use_mod_of

MAGIC = 1835365224                  # SimpleMeshFile.cHeader
STAGE = "7dtd-kit-mesh-"            # a run's own folder in LocalPrefabs, which the game searches before Mods and Data
DRAWS = ("blocks.xml", "shapes.xml", "materials.xml", "painting.xml")            # what a mod changes a block's look with
STAGED = (".tts", ".xml", ".blocks.nim", ".ins", "_signs.xml")
SIGNS_SETTLE = 5                    # seconds without another sign before the ones that are missing count as not drawn
STALE_AFTER = 60                    # seconds; a copy or a git checkout writes a POI's files moments apart


class Mesh(NamedTuple):
    """What a .mesh holds: its format version, how many meshes, vertices and triangles, how many signs it draws, and the
    box round it as (min, max), centred on the prefab in x and z."""
    version: int
    meshes: int
    vertices: int
    triangles: int
    signs: int
    box: tuple[tuple[float, ...], tuple[float, ...]] | None


def read(path: Path) -> Mesh:
    """Read a .mesh as SimpleMeshFile does; PrefabError when it's damaged or cut short."""
    import numpy as np
    d = path.read_bytes()
    vertices = triangles = signs = 0
    low, high = [], []
    try:
        magic, version, count = struct.unpack_from("<iBh", d)
        if magic != MAGIC:
            raise ValueError("not a distant mesh")
        at = 7

        def take(size, items=1):
            nonlocal at
            start, at = at, at + size * items
            if at > len(d):
                raise ValueError("cut short")
            return start

        def number():
            return struct.unpack_from("<I", d, take(4))[0]

        for _ in range(count):
            if version > 1:
                take(1, 1 + d[at])                              # its name: a length, then the text
            n = number()
            kind, scale = ("<f4", 1) if version >= 6 else ("<i2", 100)
            start = take(np.dtype(kind).itemsize * 3, n)
            if n:
                v = np.frombuffer(d, kind, n * 3, start).reshape(-1, 3) / scale
                low.append(v.min(0))
                high.append(v.max(0))
            vertices += n
            take(4 + 2 * (version > 2) + (version > 3) + (version > 4), number())       # texture coordinates
            n = number()
            take(2, n)
            triangles += n // 3
        if version >= 7:
            signs = struct.unpack_from("<H", d, take(2))[0]
        for _ in range(signs):                                  # ImposterCanvas.Write
            take(40 + (struct.unpack_from("<H", d, take(2))[0] >= 2))           # place, size, and from version 2 a flag
            size = shift = 0                                    # its library's name, after its length in 7-bit groups
            while (byte := d[take(1)]) & 0x80:
                size |= (byte & 0x7F) << shift
                shift += 7
            take(1, size | byte << shift)
            take(16 + 3)                                        # which sign, and how it's drawn
        if at != len(d):
            raise ValueError(f"{len(d) - at} bytes too many")
    except (struct.error, IndexError, ValueError) as e:
        raise PrefabError(f"{path} is not a whole .mesh file ({e}).") from e
    box = (tuple(round(float(c), 1) for c in np.min(low, 0)), tuple(round(float(c), 1) for c in np.max(high, 0))) if low else None
    return Mesh(version, count, vertices, triangles, signs, box)


def stale(base: Path) -> bool:
    """Whether the blocks were written after the .mesh, so it may show an older building."""
    mesh, blocks = base.with_name(base.name + ".mesh"), base.with_name(base.name + ".tts")
    try:
        return blocks.stat().st_mtime - mesh.stat().st_mtime > STALE_AFTER
    except OSError:
        return False


def _prefabs(cfg: Config, items: list[str]) -> list[Path]:
    from .pack import _bases
    out = [b.resolve() for b in _bases(cfg, items)]
    names = [b.name.lower() for b in out]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise PrefabError(f"Two prefabs are called {', '.join(twice)}: the game tells them apart by name only. Do them one at a time.")
    return out


def _targets(cfg: Config, bases: list[Path], out: str | None) -> dict[Path, Path]:
    folder = Path(out).expanduser().resolve() if out else None
    if folder and folder.exists() and not folder.is_dir():
        raise PrefabError(f"{folder} is not a folder.")
    targets = {b: (folder or b.parent) / f"{b.name}.mesh" for b in bases}
    data = [Path(cfg.paths[k]) / "Data" for k in ("client_dir", "server_dir") if cfg.paths.get(k)]
    links = [f for d in data if (d / "Prefabs").is_dir() for f in (d / "Prefabs").iterdir() if f.is_dir()]
    games = {f.resolve() for d in data for f in (d, d / "Prefabs", *links)}      # any of them can be a link elsewhere
    for base, target in targets.items():
        if any(target.parent.resolve().is_relative_to(g) for g in games):
            raise PrefabError(f"{base.name} is one of the game's own prefabs, whose files the kit doesn't change. "
                              "Pass an output folder (--out) for its mesh, or the path of your own prefab.")
    return targets


def _blocks(bases: list[Path]) -> dict[str, set[str]]:
    """The blocks the prefabs place -> the prefabs that place them."""
    from .scripts.tts import Prefab, read_nim
    import numpy as np
    out: dict[str, set[str]] = {}
    for base in bases:
        nim = base.with_name(base.name + ".blocks.nim")
        if not nim.is_file():
            raise PrefabError(f"{base.name} has no {nim.name}, so the game can't load it.")
        _, names = read_nim(str(nim))
        for i in np.unique(Prefab(f"{base}.tts").blocks & 0xFFFF).tolist():
            if i and names.get(i):
                out.setdefault(names[i], set()).add(base.name)
    return out


def _mods_of(bases: list[Path]) -> list[Path]:
    """The mods to load for the prefabs: those in SDTDKIT_MODS, and the one each prefab lives in when it can change how a
    block looks, one of the game's own too. They're loaded for the whole run, so prefabs that need different ones can't
    share it."""
    named = {Path(m).resolve() for m in os.environ.get("SDTDKIT_MODS", "").split(os.pathsep) if m}
    need: dict[tuple[Path, ...], str] = {}
    for base in bases:
        use_mod_of(base)
        mods = [Path(m).resolve() for m in active_mods().split(os.pathsep) if m and os.path.isdir(m)]
        need.setdefault(tuple(m for m in dict.fromkeys(mods) if m in named
                              or any((m / "Config" / f).is_file() for f in DRAWS)), base.name)
    if len(need) > 1:
        raise PrefabError("These prefabs need different mods, which would show in each other's meshes: "
                          + "; ".join(f"{name} {', '.join(m.name for m in mods) or 'none'}" for mods, name in need.items())
                          + ". Do the prefabs of one mod at a time.")
    return list(next(iter(need), ()))


def make(cfg: Config, prefabs: list[str], out: str | None = None, timeout: float = 120) -> dict:
    """Build the .mesh of each prefab (a name, a path, or a folder of them) and put it beside the prefab, or in `out`.
    Starts the agent's client for it and stops it again. It never uses one that is running: that may be someone's test,
    and what they did in the editor could show in the mesh. `timeout` is per prefab."""
    from .. import agentclient, mods
    bases = _prefabs(cfg, prefabs)
    targets = _targets(cfg, bases, out)
    blocks = _blocks(bases)
    wanted = _mods_of(bases)
    if agentclient.running(cfg):
        raise agentclient.ClientError("The agent client is running, maybe for someone's test. Stop it (`7dtd-kit client stop`) when "
                                      "nobody needs it, and run this again: a distant mesh needs a fresh one.")
    if mods.client_running():
        raise agentclient.ClientError("The player's own game is running, and Steam runs one copy at a time. Ask them to close it "
                                      "first: building a distant mesh needs the agent's own client.")
    done: list[dict] = []
    ours: list[Path] = []                                        # every folder this run makes
    try:
        _add_mods(cfg, wanted, ours)
        try:
            t0 = time.monotonic()
            agentclient.prefab_editor(cfg)
            ready = round(time.monotonic() - t0, 1)
            _check_mods(cfg, wanted)
            _check_blocks(cfg, blocks)
            local = agentclient.data_dir(cfg) / "LocalPrefabs"
            local.mkdir(exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix=STAGE, dir=local))
            ours.append(stage)
            for base in bases:
                done.append(_convert(cfg, base, stage, targets[base], timeout))
        finally:
            agentclient.stop(cfg)
    finally:
        for folder in ours:
            shutil.rmtree(folder, ignore_errors=True)
    return {"ok": all(d["ok"] for d in done), "meshes": done, "editor_ready_seconds": ready}


def _installed(cfg: Config, mod: Path) -> bool:
    """Whether the game loads this very folder anyway, from its own Mods."""
    from .. import mods
    folder = mods.client_mods_dir(cfg)
    return any(d.resolve() == mod for d in folder.iterdir()) if folder.is_dir() else False


def _add_mods(cfg: Config, wanted: list[Path], ours: list[Path]):
    """Copy these mods into the agent client's own Mods, which load ahead of the game's, adding each folder made to
    `ours`. A copy that is there already may be another version, under test: it's not ours to replace, or to draw a
    prefab with. One the game has installed stays there, in its place in the load order."""
    from .. import agentclient, mods
    wanted = [m for m in wanted if not _installed(cfg, m)]
    if not wanted:
        return
    folder = agentclient.data_dir(cfg) / "Mods"
    there = {}
    for m in folder.iterdir():
        try:
            there[mods.mod_info(m)["Name"]] = m
        except (mods.ModError, OSError):                         # one the game skips too
            continue
    for mod in wanted:
        old = folder / mod.name if os.path.lexists(folder / mod.name) else there.get(mods.mod_info(mod)["Name"])
        if old:
            raise agentclient.ClientError(f"The agent client has its own copy of {mod.name} ({old}), maybe left by a test. "
                                          "Take it out when nobody needs it, and run this again.")
    copies = Path(tempfile.mkdtemp(prefix=STAGE, dir=agentclient.home(cfg)))
    ours.append(copies)
    for mod in wanted:                                           # moved in whole, so no start ever finds half a mod
        made = Path(mods.deploy(cfg, mod, copies)["to"])
        ours.append(folder / mod.name)
        made.rename(folder / mod.name)


def _check_mods(cfg: Config, wanted: list[Path]):
    """The game goes on without a mod it can't load, or with an older copy from its own Mods folder, and would draw the
    prefab with that one's blocks."""
    from .. import agentclient, bridge, mods

    def plain(path):
        return str(path).replace("\\", "/").rstrip("/").lower()
    skipped = []
    for mod in wanted:
        found = bridge.call(cfg, "agent", "call", {"path": "ModManager.GetMod", "args": [mods.mod_info(mod)["Name"], True]},
                            timeout=60).get("result")
        ours = agentclient.game_path(cfg, agentclient.data_dir(cfg) / "Mods" / mod.name)
        if not found or not _installed(cfg, mod) and plain(found.get("Path") or found.get("<Path>k__BackingField")) != plain(ours):
            skipped.append(mod.name)
    if skipped:
        raise agentclient.ClientError(f"The game did not load {', '.join(skipped)}, which these prefabs need. "
                                      "`7dtd-kit mod load-check` on it shows why.")


def _check_blocks(cfg: Config, blocks: dict[str, set[str]]):
    """The editor quietly swaps a block it doesn't know for a placeholder, which would end up in the mesh. A mod can take
    out a block of the game's, so this asks about them all."""
    from concurrent.futures import ThreadPoolExecutor

    from .. import agentclient, bridge

    def known(name):
        return bridge.call(cfg, "agent", "call", {"path": "Block.GetBlockByName", "args": [name]}, timeout=60).get("result") is not None
    names = sorted(blocks)
    with ThreadPoolExecutor(8) as ex:                            # the game answers several in one frame
        missing = [n for n, ok in zip(names, ex.map(known, names)) if not ok]
    if missing:
        users = sorted(set().union(*(blocks[n] for n in missing)))
        raise agentclient.ClientError(f"The game doesn't know {len(missing)} blocks of {', '.join(users)}: "
                                      f"{', '.join(missing[:10])}. Name the mod that adds them in SDTDKIT_MODS, check that it "
                                      "loads (`7dtd-kit mod load-check`), or see if an installed mod takes them out.")


def _sign_blocks(cfg: Config, base: Path) -> int:
    """How many blocks with a sign's canvas the prefab places, counting those of a mod only the game has loaded, which may
    have one."""
    from .scripts.tts import Prefab, read_nim
    use_mod_of(base)
    gd = _gamedata(cfg)
    _, names = read_nim(str(base.with_name(base.name + ".blocks.nim")))
    raw = Prefab(f"{base}.tts").blocks
    own = (raw & 0xFFFF)[(raw & (1 << 30)) == 0]                 # not the other cells of a multi-block
    signs = [i for i, n in names.items() if n != "air" and (not gd.exists(n) or "TEFeatureCanvas" in (gd.composite_features(n) or ()))]
    return int(sum((own == i).sum() for i in signs))


def _wait_for_signs(game, expected: int, timeout: float):
    """The game sets signs up over a second or two after a prefab loads. A canvas can be left out of distant meshes, so
    fewer than `expected` is fine once no more turn up."""
    start = changed = time.monotonic()
    count = 0
    while count < expected and time.monotonic() - changed < SIGNS_SETTLE and time.monotonic() - start < timeout:
        found = game("call", path="PrefabHelpers.CollectImposterSignData").get("result") or []
        now = found["_count"] if isinstance(found, dict) else len(found)         # the bridge cuts long lists short
        if now != count:
            count, changed = now, time.monotonic()
        time.sleep(0.2)


def _convert(cfg: Config, base: Path, stage: Path, target: Path, timeout: float) -> dict:
    from .. import bridge
    for f in stage.iterdir():                                    # the prefab before this one
        f.unlink()
    for ext in STAGED:
        f = base.with_name(base.name + ext)
        if f.is_file():
            shutil.copyfile(f, stage / f.name)
    made = stage / f"{base.name}.mesh"

    def game(method, **params):
        return bridge.call(cfg, "agent", method, params, timeout=60)
    t0 = time.monotonic()
    # `prefab convert` would do it all at once, but it looks for signs before the game has set them up and loses them all.
    said = game("console", command=f'prefab load "{base.name}"')
    folder = str(game("inspect", path="PrefabEditModeManager.Instance.LoadedPrefab.Folder").get("value") or "")
    if not folder:
        return {"prefab": base.name, "ok": False, "error": "The game could not load it; its log says why. " + " ".join(map(str, said or [])).strip()}
    if folder.replace("\\", "/").rstrip("/").rpartition("/")[2] != stage.name:       # it writes the mesh to that folder
        return {"prefab": base.name, "ok": False, "error": f"The game found another prefab by this name first, in {folder}. Move that one away."}
    signs = _sign_blocks(cfg, base)
    _wait_for_signs(game, signs, timeout)
    try:
        game("call", path="PrefabHelpers.convert")
        while not made.is_file():               # it returns while chunks are still being built again
            if time.monotonic() - t0 > timeout:
                raise PrefabError(f"The game did not finish the mesh of {base.name} within {timeout:.0f} s, so the agent client "
                             "was stopped. `7dtd-kit client status` names its log.")
            time.sleep(0.1)
    finally:
        # Ends the game's mesh building mode. It runs between frames, and the game writes the file within one, so the
        # file is whole after this.
        game("call", path="PrefabHelpers.Cleanup")
    mesh = read(made)
    if not mesh.triangles:
        return {"prefab": base.name, "ok": False, "error": "The mesh came out empty: nothing of this prefab shows from outside."}
    replaced = target.is_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    os.close(handle)
    tmp = Path(name)
    try:
        shutil.copyfile(made, tmp)
        shutil.copymode(base.with_name(base.name + ".tts"), tmp)                 # mkstemp's is for the owner only
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return {"prefab": base.name, "ok": True, "mesh": str(target), "replaced": replaced, "bytes": target.stat().st_size,
            "triangles": mesh.triangles, "signs": mesh.signs, "sign_blocks": signs, "box": mesh.box, "seconds": round(time.monotonic() - t0, 1)}
