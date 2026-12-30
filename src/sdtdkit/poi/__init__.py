"""POI (prefab) tools: inspect, compare with vanilla tiers, vanilla's shapes and build palette, lint, design
checks, edit passes and renders."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..config import Config
from .analyze import PrefabError, compare, find, info, lint, tier_spec  # noqa: F401
from .design import design  # noqa: F401

SCRIPTS = Path(__file__).resolve().parent / "scripts"
EDIT_PASSES = {
    "strip-sleepers": ("strip_sleepers.py", "Remove sleeper blocks/volumes, the triggers that only wake them, and clear/infested quest tags."),
    "unlock-doors": ("unlock_doors.py", "Clear the locked flag on every door (legacy meta bit and composite door records)."),
    "remove-traps": ("remove_traps.py", "Remove or defuse every block the game files under SC_traps (reports barbed wire/sensors)."),
    "remove-loot": ("remove_loot.py", "Remove treasure-room blocks and valuable loot containers (swaps for trader display twins)."),
    "rebalance-sleepers": ("rebalance_sleepers.py", "Raise the loot-room fight and the total to vanilla's for the tier, within the spawn spots."),
    "blend-terrain": ("terrain.py", "Blend exposed paving into level terrain at the prefab ground layer."),
    "weather": ("weather.py", "Wear walls down: worn paint patches, chipped trim, rubble, cracks (deterministic per prefab)."),
}


# Held at one version: uv takes the newest otherwise, and 1.26.2 crashes as Python exits (K0lb3/UnityPy#412).
# Before moving it, run a render and `poi shapes --rebuild` with the new one.
UNITYPY = "UnityPy==1.25.4"


def _unity_python(uv: str) -> list[str]:
    """The command that runs a bundled script with UnityPy (scripts/render), up to the script's path."""
    packages = (UNITYPY, "numpy", "pillow", "lz4", "texture2ddecoder")
    return [uv, "run", "-q", "--no-project", "--python", "3.12", *(a for p in packages for a in ("--with", p)), "python", "-I"]


def _env(cfg: Config) -> dict:
    """Environment for a bundled script run as a subprocess: the game folder, the current call's mods, and the folder
    with the config files those mods patch (SDTDKIT_CONFIG; the scripts' gamedata.config_dir reads it)."""
    from .analyze import _game, active_mods
    from ..gamedata import mod_config
    env = dict(os.environ)
    env["SEVEN_DAYS_TO_DIE"] = str(_game(cfg))
    env["SDTDKIT_MODS"] = active_mods()
    env.pop("SDTDKIT_CONFIG", None)
    mods = [p for p in active_mods().split(os.pathsep) if p and os.path.isdir(p)]
    if mods:
        env["SDTDKIT_CONFIG"] = str(mod_config(cfg, _game(cfg), mods))
    env["POI_RENDER_CACHE"] = str(cfg.cache_dir / "render")
    return env


def config(cfg: Config) -> dict:
    """Where the POI scripts read blocks.xml, shapes.xml and painting.xml for the mods in SDTDKIT_MODS and the game in
    SEVEN_DAYS_TO_DIE (`7dtd-kit poi config`; a build script run on its own asks this)."""
    from .analyze import _game, active_mods
    from ..gamedata import mod_config
    game = Path(os.environ.get("SEVEN_DAYS_TO_DIE") or _game(cfg))       # the install the script reads
    mods = [p for p in active_mods().split(os.pathsep) if p and os.path.isdir(p)]
    return {"dir": str(mod_config(cfg, game, mods) if mods else game / "Data/Config"), "mods": mods}


def edit(cfg: Config, operation: str, src: str, out: str, extra: list[str] | None = None) -> dict:
    """Run one of the bundled edit passes: reads <src base>, writes <out base> (.tts and friends)."""
    if operation not in EDIT_PASSES:
        raise PrefabError(f"Unknown edit {operation!r}. Choose from: {', '.join(EDIT_PASSES)}")
    base = find(cfg, src)
    out_base = Path(out).expanduser()
    # Some passes only write the TTS. Never leave it paired with a previous output's ID map.
    sidecars = (".xml", ".blocks.nim", ".ins", ".mesh", ".jpg", "_signs.xml")
    for ext in (".tts", *sidecars):
        dest = out_base.with_name(out_base.name + ext)
        if os.path.lexists(dest):
            raise PrefabError(f"{dest} already exists. Choose a fresh output base for each edit.")
    out_base.parent.mkdir(parents=True, exist_ok=True)
    # Two concurrent passes can both see a fresh base. Stage privately, then claim the TTS
    # first with a no-overwrite link before publishing any sidecars.
    with tempfile.TemporaryDirectory(dir=out_base.parent) as tmp:
        staged = Path(tmp).absolute() / out_base.name
        script = SCRIPTS / EDIT_PASSES[operation][0]
        p = subprocess.run([sys.executable, "-I", str(script), str(base.absolute()), str(staged), *(extra or [])],
                           capture_output=True, encoding="utf-8", errors="replace", env=_env(cfg))
        # Passes that only rewrite the .tts leave the other files to the caller; copy them forward if missing.
        copied = []
        for ext in sidecars:
            s, d = base.with_name(base.name + ext), staged.with_name(staged.name + ext)
            if p.returncode == 0 and s.is_file() and not d.exists():
                shutil.copy2(s, d)
                copied.append(d.name)
        if p.returncode == 0 and base.name != out_base.name and Path(f"{base}_signs.xml").is_file():
            from .scripts.tts import Prefab
            dest = Path(f"{staged}.tts")
            prefab = Prefab(dest)
            dest.write_bytes(prefab.rename_sign_library(base.name, out_base.name))
        if p.returncode == 0:
            published = []
            try:
                for ext in (".tts", *sidecars):
                    src_file = Path(f"{staged}{ext}")
                    if src_file.is_file():
                        dest = Path(f"{out_base}{ext}")
                        os.link(src_file, dest)
                        published.append(dest)
            except OSError as exc:
                for path in published:
                    path.unlink()
                if isinstance(exc, FileExistsError):
                    raise PrefabError(f"{dest} already exists. Choose a fresh output base for each edit.") from exc
                raise
    return {"ok": p.returncode == 0, "operation": operation, "from": str(base), "to": str(out_base),
            "copied_unchanged": copied, "output": (p.stdout + p.stderr).replace(str(staged), str(out_base)).strip().splitlines()[-40:]}


def render(cfg: Config, src: str, out_png: str, options: list[str] | None = None) -> dict:
    """Textured render with the game's own models (UnityPy via uv, then headless Blender Cycles; ~15 s, first run
    also extracts and caches game assets)."""
    base = find(cfg, src)
    uv = cfg.tool("uv") or shutil.which("uv")
    blender = cfg.tool("blender") or shutil.which("blender")
    if not uv or not blender:
        raise PrefabError("Rendering needs both uv and blender on PATH (or in the kit config tools section).")
    env = _env(cfg)
    opts = options or []
    with tempfile.TemporaryDirectory(prefix="poi-scene-") as scene:
        a = subprocess.run([*_unity_python(uv), str(SCRIPTS / "render" / "build_scene.py"), str(base), scene, *opts],
                           capture_output=True, encoding="utf-8", errors="replace", env=env)
        if a.returncode != 0:
            return {"ok": False, "stage": "build_scene", "output": (a.stdout + a.stderr).splitlines()[-25:]}
        b = subprocess.run([blender, "-b", "--factory-startup", "-P", str(SCRIPTS / "render" / "render_blender.py"), "--",
                            scene, str(Path(out_png).expanduser().resolve()), *opts], capture_output=True, encoding="utf-8", errors="replace", env=env)
    ok = b.returncode == 0 and Path(out_png).expanduser().is_file()
    lines = [l for l in (b.stdout + b.stderr).splitlines() if l.startswith(("wrote", "Error", "Traceback", "  File"))]
    return {"ok": ok, "image": str(Path(out_png).expanduser().resolve()), "output": lines[-15:],
            "options": "--ymax N (cut above layer N), --from deg, --pitch deg, --zoom f, --target x,y,z, --span cells, --size WxH"}


# --- MCP registration (imported by sdtdkit.extras when the MCP server starts) ---------------------
def _register():
    from ..mcp_server import _cfg, tool

    @tool
    def poi_info(prefab: str, census: bool = True) -> dict:
        """A prefab's properties (tier, size, tags, quest tags, sleeper volumes, markers) and a block census by role
        (loot containers, sleepers, doors, traps, lights). prefab: a path, or a name found in the game or Mods."""
        return info(_cfg(), prefab, with_census=census)

    @tool
    def poi_tier_spec(tier: int, census: bool = True, refresh: bool = False) -> dict:
        """What the game's own POIs of a DifficultyTier (0-5) look like: size bands, sleeper volumes and spawns, loot
        containers, quest-tag and zone-tag shares, and typical examples. Use before designing a POI for a tier."""
        return tier_spec(_cfg(), tier, with_census=census, refresh=refresh)

    @tool
    def poi_compare(prefab: str, tier: int | None = None) -> dict:
        """Where a prefab sits against vanilla POIs of its tier (or a given tier), figure by figure."""
        return compare(_cfg(), prefab, tier)

    @tool
    def poi_lint(path: str) -> dict:
        """Problems that keep a POI mod or prefab out of the game or world generation: folder layout, missing files,
        Tags, YOffset, size mismatch, quest tags without content, wilderness markers, unknown blocks, tier outliers."""
        return lint(_cfg(), path)

    @tool
    def poi_design(prefab: str, tier: int | None = None, refresh: bool = False) -> dict:
        """Design checks a load test can't catch, measured against vanilla POIs of the tier: chairs beside desks,
        wall furniture standing in the open, stairs that need a jump at the top or hang at the bottom, hollow stairs
        on cubes, false floors with no way round, banded paints (trim, baseboard) run up a column, a loot room
        behind a vault door or steel walls where the theme has none, gated doors (key racks / switches) that are
        unwired or locked in behind their own door, props facing the wall with their back to the room, seats
        facing away from their table, blocked fridges, toilet privacy and stall construction, low medicine cabinets,
        indoor park benches, art on stairs, blocked approaches, landing and fence gaps, matching appliances,
        picture density, sleeper pacing, terrain seams, raised parking stripes, floor debris and wall decor, exterior wear and broken
        windows, and detail: the share of plain cubes overall and per part of the building, shapes in use and
        window trim, each with what vanilla builds there. First call per tier measures vanilla (a few minutes),
        then it's cached."""
        return design(_cfg(), prefab, tier, refresh)

    @tool
    def poi_palette(theme: str = "all", part: str | None = None) -> dict:
        """What the game's own POIs build each part of a building from, for a theme (residential, commercial,
        industrial, downtown, rural, countrytown, countryresidential, wilderness, oldwest, all): materials, shapes,
        paints and props for outside walls and their top and bottom courses, inside walls, floors, ceilings, roofs
        and the lot, with shares. Use before choosing blocks: vanilla structure is under half plain cubes.
        part: wall_out, wall_out_top, wall_out_base, wall_in, wall_in_top, wall_in_base, floor, ceiling, roof, lot."""
        from . import catalog
        return catalog.palette(_cfg(), theme, part)

    @tool
    def poi_schemes(theme: str = "all", material: str | None = None, limit: int = 40) -> dict:
        """How the game's own POIs finish their outsides, for a theme: the wall finishes (material and paint) each
        POI is built in, most used first, with its bottom course and roof, and how much of the walls is bare
        concrete. Pick a POI's outside from here before building; give each POI in a pack its own main finish.
        material: only POIs whose main or second wall finish is this material (wood, brick, corrugatedMetal...)."""
        from . import catalog
        return catalog.schemes(_cfg(), theme, material, limit)

    @tool
    def poi_pack(prefabs: list[str]) -> dict:
        """A pack of POIs side by side: each one's outside finishes (walls, bottom course, roof) and whether the
        pack looks alike from the street, against random packs of vanilla POIs of the same themes. Findings:
        pack-looks-alike (with the most alike pairs) and pack-shared-finish. prefabs: names, paths or folders."""
        from . import pack
        return pack.compare(_cfg(), prefabs)

    @tool
    def poi_shape(shape: str, render_png: str | None = None) -> dict:
        """One block shape (crown, windowTrim, wedge60Tip, or woodShapes:crown): its size and where it sits in its
        cell, how vanilla uses it (what stands on each side of it, which part of a building, which POIs use it
        most) and the rotation for each usual placement. render_png: also render it at rotations 0-3 by a wall."""
        from . import catalog
        return catalog.shape_report(_cfg(), shape, render_png)

    @tool
    def poi_shapes(search: str | None = None, category: str | None = None, where: str | None = None, limit: int = 60) -> dict:
        """The game's block shapes, most used in vanilla POIs first. search: text in the name; category: the game's
        own (Trim, Wedge, Windows, Round, Deco, Square, Poles, Catwalks, Stairs, Destruction); where: a part of a
        building (see poi_palette), to list what vanilla uses there."""
        from . import catalog
        return catalog.shape_list(_cfg(), search, category, where, limit)

    @tool
    def poi_examples(block: str, render_png: str | None = None, pick: int = 0) -> dict:
        """Vanilla POIs that use a block or shape, most placements first, with a cell in each. render_png: a close-up
        render of that place in the POI (pick: which example). Use to see how the game uses a piece before copying it."""
        from . import catalog
        return catalog.examples(_cfg(), block, render_png, pick=pick)

    @tool
    def poi_parts(search: str | None = None) -> dict:
        """The game's ready-made parts (porches, sheds, rooftop clutter, signs, fences, doorways, furniture groups)
        with their sizes. Builder.stamp(part, x, y, z, turns) copies one into a prefab; poi_render shows one."""
        from . import catalog
        return catalog.parts(_cfg(), search)

    @tool
    def poi_facing(block: str, render_png: str | None = None) -> dict:
        """Which way a prop faces at rotation 0 and the rotation that makes it face / put its back to each side.
        Props don't share a front (toilets, ATMs, oldChair1, wall clocks face south at rotation 0; most others north;
        booth benches east; corner couches have two backs), so look a prop up before choosing its rotation.
        render_png: also render it at rotations 0-3 seen from the south, to check by eye."""
        from .facing import report
        return report(_cfg(), block, render_png)

    @tool
    def poi_edit(operation: str, src: str, out: str, extra_args: list[str] | None = None) -> dict:
        """Run an edit pass from prefab <src> to a fresh <out> base path: strip-sleepers, unlock-doors, remove-traps,
        remove-loot, rebalance-sleepers, blend-terrain, weather (extra_args e.g. ['--amount', '1.5'])."""
        return edit(_cfg(), operation, src, out, extra_args)

    @tool
    def poi_mesh(prefabs: list[str], out_dir: str | None = None) -> dict:
        """Build the distant mesh of prefabs (<name>.mesh, what the game shows of a POI from far away) and put it beside
        each one, replacing an old one, or in out_dir. Do this last, after the final change to the blocks. Starts the
        agent's hidden game client in the Prefab Editor (about a minute, then seconds per prefab) and stops it again, so
        the player's own game must be closed. Pass the POIs of one mod together. prefabs: names, paths or folders. The prefab itself is not touched."""
        import json
        # A process of its own: when the MCP host closes, this one just ends, while that one still stops the game and
        # takes its files away.
        p = subprocess.run([sys.executable, "-m", "sdtdkit.cli", "poi", "mesh", *(["--out", out_dir] if out_dir else []), "--", *prefabs],
                           stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace")
        try:
            res = json.loads(p.stdout)
        except ValueError:
            raise PrefabError(f"poi mesh failed (exit code {p.returncode}): {(p.stderr or p.stdout).strip()[-1500:]}") from None
        if "error" in res:
            raise PrefabError(res["message"])
        return res

    @tool
    def poi_render(prefab: str, out_png: str, options: list[str] | None = None) -> dict:
        """Render a prefab with the game's real models and textures to a PNG (needs uv and blender). Show the image
        to the user while working on a POI. options e.g. ['--from', '135', '--pitch', '35', '--ymax', '6']."""
        return render(_cfg(), prefab, out_png, options)


if "sdtdkit.mcp_server" in sys.modules:
    _register()
