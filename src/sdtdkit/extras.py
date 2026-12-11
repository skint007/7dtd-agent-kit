"""MCP tools for the AgentBridge mod, POI prefabs and props (kept apart so mcp_server.py stays readable)."""

from __future__ import annotations

from pathlib import Path

from .mcp_server import _cfg, tool


@tool
def bridge_call(target: str, method: str, params: dict | None = None, timeout: float = 30) -> object:
    """Call the AgentBridge mod inside a running game. target: an instance name, or 'client' for the player's game.
    Methods: help, info, console, players, entities, entity, spawn, remove, hold, teleport, anchor_add,
    anchor_remove, anchors, clock, blocks_get, blocks_set, stability, prefab_place, prefabs_near, screenshot
    (client), inspect, call, log_marker. Call method 'help' for parameters.
    Headless AI recipe: anchor_add at the spot, spawn (held), then poll entity to watch ai_tasks_running/pos."""
    from . import bridge
    return bridge.call(_cfg(), target, method, params, timeout=timeout)


@tool
def bridge_wait_until(target: str, method: str, params: dict, path: str, op: str = "truthy", value: object = None,
                      timeout: float = 60, interval: float = 1.0) -> dict:
    """Poll a bridge method until result[path] satisfies op (==, !=, >, <, contains, truthy, falsy) against value.
    path is dotted into the result, e.g. 'pos.0' or 'ai_tasks_running'."""
    from . import bridge
    return bridge.wait_until(_cfg(), target, method, params, path, op, value, timeout=timeout, interval=interval)


@tool
def bridge_install(to: str = "client", force: bool = False) -> dict:
    """Install the AgentBridge mod into the game client's Mods ('client') or an instance. Test setups only:
    the client must run without EasyAntiCheat to load it, and needs a restart."""
    from . import bridge
    return bridge.install(_cfg(), to, force=force)


@tool
def client_launch(hidden: bool = True, width: int = 1280, height: int = 720) -> dict:
    """Start the agent's own game client: hidden (headless gamescope on Linux), with its own saves, settings and
    Proton prefix, and the AgentBridge loaded. Drive it with bridge_call target='agent'."""
    from . import agentclient
    return agentclient.launch(_cfg(), hidden=hidden, width=width, height=height)


@tool
def client_play(world: str = "Navezgane", name: str = "AgentTest", fresh: bool = False, connect: str | None = None) -> dict:
    """Agent client: launch if needed, then load a local world (or join `connect`: an instance name or host:port),
    answer the spawn screen, and return once the player is in with input working."""
    from . import agentclient
    return agentclient.play(_cfg(), world=world, name=name, fresh=fresh, connect=connect)


@tool
def client_screenshot(out: str | None = None) -> dict:
    """Screenshot the agent client; returns the PNG path (read it to see the game)."""
    from . import agentclient
    return agentclient.screenshot(_cfg(), out)


@tool
def client_stop() -> dict:
    """Quit the agent client."""
    from . import agentclient
    return agentclient.stop(_cfg())


from . import poi as _poi  # noqa: E402,F401  (registers the POI tools)
from . import props as _props  # noqa: E402,F401  (registers the props tools)

__all__ = ["bridge_call", "bridge_wait_until", "bridge_install", "client_launch", "client_play", "client_screenshot",
           "client_stop", "Path"]
