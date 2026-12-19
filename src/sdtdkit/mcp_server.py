"""MCP server over stdio. Every tool is a thin wrapper over the same functions the CLI uses."""

from __future__ import annotations

import functools
import traceback
from pathlib import Path

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__
from . import config as cfgmod

INSTRUCTIONS = """\
Tools for building and testing 7 Days to Die mods and POIs.

Before anything else call `setup_status`. If `configured` is false, call `setup_detect`, show the user every
finding listed in `ask_user_about` (with its evidence) and ask them to confirm or correct it, then save with
`setup_write`. Never guess install paths. If `setup_status` has `update` (a newer kit is out) or `outdated` (the
installed skill or bridge mod is behind this kit), tell the user once, with what changed and the command to run.

Typical loop for a mod change: `xml_check` (offline, seconds) -> `mod_load_check` (boots a throwaway dedicated
server with only that mod, ~30-60 s) -> `server_create`/`server_start` with the mod and `server_console` to
exercise it -> `mod_deploy` to='client' when the user wants to play it (the game must be restarted to load mods).
Use `vanilla_*` to read the game's own XML (inheritance resolved) and `decompile_*` for game code.
Headless servers do not run AI or build terrain colliders unless a player (or the AgentBridge mod) keeps the
area active; say what you could not verify.
"""

mcp = MCPServer("7dtd-kit", instructions=INSTRUCTIONS, version=__version__)


def _cfg():
    return cfgmod.load()


def tool(fn):
    """Register a blocking function as an MCP tool that runs in a worker thread, with its own copy of the context
    (anyio.to_thread), so per-call state such as the active mod list can't leak between calls. Failures are raised
    as ToolError, so clients see them as errors (isError) with a plain-language message."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        def call():
            from .poi.analyze import MODS
            MODS.set(None)    # start from the user's SDTDKIT_MODS; the worker's copied context keeps this call's own
            try:
                return fn(*args, **kwargs), None
            except cfgmod.NotConfigured as e:
                return None, f"not_configured: {e}"
            except Exception as e:  # report, don't crash the server
                known = type(e).__name__ in ("ServerError", "ModError", "ConsoleError", "DecompileError",
                                             "VanillaError", "BridgeError", "PrefabError", "ClientError", "PropsError", "FileNotFoundError")
                msg = f"{type(e).__name__}: {e}"
                if not known:
                    msg += "\n" + traceback.format_exc()[-2500:]
                return None, msg
        result, error = await anyio.to_thread.run_sync(call)
        if error:
            raise ToolError(error)
        return result

    return mcp.tool()(wrapper)


# --- setup ------------------------------------------------------------------------------------

@tool
def setup_status() -> dict:
    """Whether the kit is configured, the paths it uses, and problems with them. Call this first."""
    from . import setup
    return setup.status()


@tool
def kit_version() -> dict:
    """This kit's version, the newest published one (checks GitHub now), what changed since, how to update, and
    whether the installed skill copies or the AgentBridge mod in the game are older than the kit."""
    from . import versions
    return versions.report(_cfg(), force=True)


@tool
def setup_detect(project_dir: str | None = None, quick: bool = False) -> dict:
    """Find the game, dedicated server, game data/log folders and tools automatically. Writes nothing.
    Show the user each item in `ask_user_about` before saving."""
    from . import detect
    return detect.detect(deep=not quick, project_dir=Path(project_dir) if project_dir else Path.cwd())


@tool
def setup_write(settings: dict[str, str] | None = None, accept_detected: bool = True) -> dict:
    """Save config. `settings` keys: client_dir, client_data_dir, client_log_dir, server_dir, work_dir, cache_dir,
    client_kind, tools.<name>. With accept_detected, detected values fill anything not given."""
    from . import setup
    return setup.write(settings or {}, from_detect=accept_detected)


# --- servers ----------------------------------------------------------------------------------

@tool
def server_list() -> list:
    """All test server instances and whether they are running."""
    from . import server
    return server.list_instances(_cfg())


@tool
def server_create(name: str, world: str = "Navezgane", seed: str | None = None, size: int | None = None,
                  settings: dict[str, str] | None = None) -> dict:
    """New isolated dedicated-server instance (own ports, saves and Mods folder). world: Navezgane, a Pregen
    world (e.g. Pregen06k01), an existing generated world's name, or RWG (with seed/size). settings: any
    serverconfig.xml property, e.g. {"GameDifficulty": "3", "BloodMoonFrequency": "0"}."""
    from . import server
    return server.create(_cfg(), name, world=world, seed=seed, size=size, settings=settings)


@tool
def server_configure(name: str, settings: dict[str, str]) -> dict:
    """Change serverconfig.xml properties of a stopped instance."""
    from . import server
    return server.configure(_cfg(), name, settings)


@tool
def server_start(name: str, mods: list[str] | None = None, fresh: bool = False, timeout: float = 900) -> dict:
    """Start an instance and wait until the world is loaded. `mods`: mod folders to deploy into this instance
    first. `fresh`: delete its save first. Returns load time, loaded mods and deduplicated log problems."""
    from . import server
    return server.start(_cfg(), name, mods, fresh=fresh, timeout=timeout)


@tool
def server_wait(name: str, timeout: float = 900) -> dict:
    """Wait for a started instance to finish loading."""
    from . import server
    return server.wait_ready(_cfg(), name, timeout)


@tool
def server_stop(name: str) -> dict:
    """Shut an instance down cleanly (falls back to killing it)."""
    from . import server
    return server.stop(_cfg(), name)


@tool
def server_status(name: str) -> dict:
    """Running/ready state, ports, deployed mods and the shared mods every instance also loads."""
    from . import server
    return server.status(_cfg(), name)


@tool
def server_delete(name: str) -> dict:
    """Delete a stopped instance and its saves."""
    from . import server
    return server.delete(_cfg(), name)


@tool
def server_console(name: str, commands: list[str], quiet: float = 0.8, max_wait: float = 30) -> list:
    """Run console commands (e.g. 'version', 'lp', 'le', 'help', 'spawnentity', 'settime', mod commands) over telnet.
    Returns each command's output and any warnings/errors the server logged meanwhile."""
    from . import server
    return server.console(_cfg(), name, commands, quiet=quiet, max_wait=max_wait)


@tool
def server_log(name: str, tail: int = 80, problems_only: bool = False, grep: str | None = None,
               previous: bool = False) -> dict:
    """Read an instance's log with known harmless noise removed. problems_only: deduplicated warnings/errors."""
    from . import server
    return server.log(_cfg(), name, tail=tail, problems_only=problems_only, grep=grep, previous=previous)


# --- mods -------------------------------------------------------------------------------------

@tool
def mod_info(path: str) -> dict:
    """Parse a mod folder's ModInfo.xml (name, version, assemblies)."""
    from . import mods
    return mods.mod_info(Path(path))


@tool
def mod_deploy(path: str, to: str = "client", force: bool = False) -> dict:
    """Copy a mod folder (without source/build files) into the game client's Mods (to='client') or an instance
    (to=<instance name>). Refuses to overwrite a copy the kit did not make or that changed since, unless force."""
    from . import mods, server
    cfg = _cfg()
    if to == "client":
        return mods.deploy_to_client(cfg, Path(path), force=force)
    inst = server.Instance(cfg, to)
    inst.state()
    return mods.deploy(cfg, Path(path), inst.mods_dir, force=force)


@tool
def mod_load_check(paths: list[str], world: str = "Navezgane", timeout: float = 900) -> dict:
    """Boot a throwaway server with exactly these mods; report whether each loaded, XML patches that did not apply,
    exceptions mentioning the mod or what it defines, config files the game failed to load (`game_data_failed`, which
    fails the check whatever caused it), plus the offline xml_check. ~30-60 s."""
    from . import mods
    return mods.load_check(_cfg(), [Path(p) for p in paths], world=world, timeout=timeout)


@tool
def xml_check(path: str, dependencies: list[str] | None = None) -> dict:
    """Offline check of a mod's Config XML against the installed game: every patch's xpath matches, patch ops are
    valid, referenced names (Extends, recipe ingredients, loot entries, buffs) exist afterwards, Localization.csv."""
    from . import xmlcheck
    return xmlcheck.check_mod(_cfg(), Path(path), deps=[Path(d) for d in dependencies or []])


# --- client -----------------------------------------------------------------------------------

@tool
def client_status() -> dict:
    """Is the game client running, its newest log, mods it loaded and mods installed in its Mods folder."""
    from . import client
    return client.status(_cfg())


@tool
def client_log(tail: int = 80, problems_only: bool = False, grep: str | None = None) -> dict:
    """Read the game client's newest log (noise removed). Use after the user plays a test session."""
    from . import client
    return client.log(_cfg(), tail=tail, problems_only=problems_only, grep=grep)


# --- vanilla data -----------------------------------------------------------------------------

@tool
def vanilla_get(kind: str, name: str, resolved: bool = True, mods: list[str] | None = None) -> dict:
    """One definition from the game's XML. kind: item, block, entity, buff, recipe, lootgroup, lootcontainer,
    quest, modifier, perk, skill, sound, material, shape, trader, traderitems, navobject, entitygroup, or a file
    name. Items/blocks/entities have inheritance resolved; items/blocks also list recipes, loot groups, traders
    and unlocks. mods: apply these mod folders' patches first."""
    from . import vanilla
    return vanilla.get(_cfg(), kind, name, resolved=resolved, mods=mods)


@tool
def vanilla_search(query: str, kind: str | None = None, limit: int = 40) -> dict:
    """Regex search over internal names AND English display names ('Lever Action' finds gunRifleT2LeverActionRifle)."""
    from . import vanilla
    return vanilla.search(_cfg(), query, kind=kind, limit=limit)


@tool
def vanilla_where_used(name: str, limit: int = 60) -> dict:
    """Every element in every config file whose attributes name this item/block/buff/group."""
    from . import vanilla
    return vanilla.where_used(_cfg(), name, limit=limit)


@tool
def vanilla_loot(name: str, limit: int = 40) -> dict:
    """Which loot containers (and example container blocks) can drop an item, with the group chain and attributes."""
    from . import vanilla
    return vanilla.loot_sources(_cfg(), name, limit=limit)


# --- decompiled code --------------------------------------------------------------------------

@tool
def decompile_type(type_name: str, member: str | None = None, assembly: str = "Assembly-CSharp") -> dict:
    """C# source of a game type (nested: Outer+Inner). member: regex to return only matching members.
    Cached per game build. assembly can be another Managed dll name or a path to a mod dll."""
    from . import decompile
    return decompile.type_source(_cfg(), type_name, assembly=assembly, member=member)


@tool
def decompile_search(pattern: str, assembly: str = "Assembly-CSharp", limit: int = 60) -> dict:
    """Regex search over the whole decompiled assembly (decompiles it first if needed: a few minutes, once per build)."""
    from . import decompile
    return decompile.search(_cfg(), pattern, assembly=assembly, limit=limit)


def main():
    from . import extras  # noqa: F401  (registers bridge, POI and props tools)
    mcp.run("stdio")
