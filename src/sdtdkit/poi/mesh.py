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
from .analyze import PrefabError, _gamedata, active_mods, use_mod_of, vanilla_only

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
            take(1, 1 + d[at])                                  # its library's name, short enough for one length byte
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


def _mod_blocks(cfg: Config, bases: list[Path]) -> dict[str, set[str]]:
    """The blocks the prefabs place that the game itself doesn't have -> the prefabs that place them."""
    from .scripts.tts import Prefab, read_nim
    import numpy as np
    out: dict[str, set[str]] = {}
    with vanilla_only():
        gd = _gamedata(cfg)
    for base in bases:
        nim = base.with_name(base.name + ".blocks.nim")
        if not nim.is_file():
            raise PrefabError(f"{base.name} has no {nim.name}, so the game can't load it.")
        _, names = read_nim(str(nim))
        for i in np.unique(Prefab(f"{base}.tts").blocks & 0xFFFF).tolist():
            name = names.get(i)
            if i and name and not gd.exists(name):
                out.setdefault(name, set()).add(base.name)
    return out


def _mods_of(bases: list[Path]) -> list[Path]:
    """The mods in use for any of the prefabs (SDTDKIT_MODS and the mod each one lives in) that can change how a block
    looks, one of the game's own too."""
    out: list[Path] = []
    for base in bases:
        use_mod_of(base)
        out += [Path(m).resolve() for m in active_mods().split(os.pathsep) if m and os.path.isdir(m)]
    return [m for m in dict.fromkeys(out) if any((m / "Config" / f).is_file() for f in DRAWS) or any(m.glob("*.dll"))]


def make(cfg: Config, prefabs: list[str], out: str | None = None, timeout: float = 120) -> dict:
    """Build the .mesh of each prefab (a name, a path, or a folder of them) and put it beside the prefab, or in `out`.
    Starts the agent's client and stops it again; one that is already at its main menu or in the Prefab Editor with
    nothing unsaved is used, and left in the editor. `timeout` is per prefab."""
    from .. import agentclient, bridge, mods
    bases = _prefabs(cfg, prefabs)
    targets = _targets(cfg, bases, out)
    custom = _mod_blocks(cfg, bases)
    was_running = agentclient.running(cfg)
    if not was_running and mods.client_running():
        raise agentclient.ClientError("The player's own game is running, and Steam runs one copy at a time. Ask them to close it "
                                      "first: building a distant mesh needs the agent's own client.")
    wanted = _mods_of(bases)
    if was_running and wanted:
        raise agentclient.ClientError(f"These prefabs need {', '.join(m.name for m in wanted)}, and the agent client is already running "
                                      "without the kit's copy. Stop it (`7dtd-kit client stop`) when nobody needs it, and run this again.")
    done: list[dict] = []
    added: list[Path] = []
    stage = None
    stuck = False
    try:
        added += _add_mods(cfg, wanted)
        t0 = time.monotonic()
        agentclient.prefab_editor(cfg)
        ready = round(time.monotonic() - t0, 1)
        _check_blocks(cfg, custom)
        local = agentclient.data_dir(cfg) / "LocalPrefabs"
        local.mkdir(exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=STAGE, dir=local))
        try:
            for base in bases:
                done.append(_convert(cfg, base, stage, targets[base], timeout))
        except BaseException:
            stuck = True
            raise
    finally:
        try:
            if not was_running or stuck:          # a mesh the game is still building would go to whatever is loaded next
                agentclient.stop(cfg)
            elif stage:                           # not the simplified copy, which is gone after this
                bridge.call(cfg, "agent", "call", {"path": "PrefabEditModeManager.Instance.NewVoxelPrefab"}, timeout=60)
        finally:
            for folder in [*added, *([stage] if stage else [])]:                 # only what this run made
                shutil.rmtree(folder, ignore_errors=True)
    res: dict = {"ok": all(d["ok"] for d in done), "meshes": done, "editor_ready_seconds": ready}
    if was_running:
        res["client"] = "The agent client is still in the Prefab Editor (`7dtd-kit client stop` ends it)."
    return res


def _add_mods(cfg: Config, wanted: list[Path]) -> list[Path]:
    """Copy these mods into the agent client's own Mods, which load ahead of the game's, and return the copies. A copy
    that is there already may be another version, under test: it's not ours to replace, or to draw a prefab with."""
    from .. import agentclient, mods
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
    added = []
    try:
        for mod in wanted:
            added.append(folder / mod.name)
            mods.deploy(cfg, mod, folder)
    except BaseException:
        for copy in added:
            shutil.rmtree(copy, ignore_errors=True)
        raise
    return added


def _check_blocks(cfg: Config, custom: dict[str, set[str]]):
    """The editor quietly swaps a block it doesn't know for a placeholder, which would end up in the mesh."""
    from .. import agentclient, bridge
    missing = [n for n in sorted(custom)
               if bridge.call(cfg, "agent", "call", {"path": "Block.GetBlockByName", "args": [n]}).get("result") is None]
    if missing:
        users = sorted(set().union(*(custom[n] for n in missing)))
        raise agentclient.ClientError(f"The game doesn't know {len(missing)} blocks of {', '.join(users)}: "
                                      f"{', '.join(missing[:10])}. Name the mod that adds them in SDTDKIT_MODS, "
                                      "or check that it loads (`7dtd-kit mod load-check`).")


def _sign_blocks(cfg: Config, base: Path) -> int:
    """How many blocks with a sign's canvas the prefab places."""
    from .scripts.tts import Prefab, read_nim
    use_mod_of(base)
    gd = _gamedata(cfg)
    _, names = read_nim(str(base.with_name(base.name + ".blocks.nim")))
    raw = Prefab(f"{base}.tts").blocks
    own = (raw & 0xFFFF)[(raw & (1 << 30)) == 0]                 # not the other cells of a multi-block
    signs = [i for i, n in names.items() if "TEFeatureCanvas" in (gd.composite_features(n) or ())]
    return int(sum((own == i).sum() for i in signs))


def _wait_for_signs(game, expected: int, timeout: float):
    """The game sets signs up over a second or two after a prefab loads. A canvas can be left out of distant meshes, so
    fewer than `expected` is fine once no more turn up."""
    start = changed = time.monotonic()
    count = 0
    while count < expected and time.monotonic() - changed < SIGNS_SETTLE and time.monotonic() - start < timeout:
        now = len(game("call", path="PrefabHelpers.CollectImposterSignData").get("result") or [])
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
