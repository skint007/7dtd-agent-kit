"""Talk to the AgentBridge mod running inside a test server instance or the game client."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import Config, NotConfigured


class BridgeError(Exception):
    pass


def bundled_mod() -> Path:
    here = Path(__file__).resolve().parent
    for c in (here / "_bridge" / "AgentBridge", here.parents[1] / "bridge" / "AgentBridge"):
        if (c / "AgentBridge.dll").is_file():
            return c
    raise BridgeError("The AgentBridge mod is not bundled with this install (bridge/AgentBridge/AgentBridge.dll missing).")


def info_file(cfg: Config, target: str) -> Path:
    if target == "agent":  # the client the kit launched (7dtd-kit client launch)
        from . import agentclient
        return agentclient.data_dir(cfg) / "AgentBridge" / "bridge.json"
    if target == "client":
        return cfg.path("client_data_dir", must_exist=False) / "AgentBridge" / "bridge.json"
    from . import server
    inst = server.Instance(cfg, target)
    inst.state()
    return inst.data_dir / "AgentBridge" / "bridge.json"


def _endpoint(cfg: Config, target: str) -> dict:
    f = info_file(cfg, target)
    if not f.is_file():
        where = ("the game client's Mods folder (`7dtd-kit bridge install --to client`, then restart the game)" if target == "client"
                 else "the agent client: start it with `7dtd-kit client launch`" if target == "agent"
                 else f"instance {target!r} (it is added automatically on start unless the instance was created with bridge off)")
        raise BridgeError(f"No AgentBridge running for {target!r} ({f} missing). Install it into {where}.")
    return json.loads(f.read_text())


def call(cfg: Config, target: str, method: str, params: dict | None = None, timeout: float = 30) -> object:
    ep = _endpoint(cfg, target)
    body = json.dumps({"method": method, "params": params or {}}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{ep['port']}/rpc", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {ep['token']}", "Content-Type": "application/json"})
    # Never send the token through a proxy (HTTP_PROXY is honoured by urlopen and may not exempt 127.0.0.1).
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        data = json.loads(e.read() or b"{}")
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise BridgeError(f"AgentBridge for {target!r} did not answer on port {ep['port']} ({e}). Is the game still running?") from e
    if not data.get("ok"):
        raise BridgeError(data.get("error", "unknown bridge error"))
    return data.get("result")


def wait_until(cfg: Config, target: str, method: str, params: dict, path: str, op: str, value, timeout: float = 60,
               interval: float = 1.0) -> dict:
    """Poll a bridge method until a value in its result satisfies a condition (e.g. an NPC reached a spot)."""
    t0 = time.monotonic()
    last = None
    while time.monotonic() - t0 < timeout:
        res = call(cfg, target, method, params)
        cur = res
        for key in [k for k in path.split(".") if k]:
            cur = cur[int(key)] if isinstance(cur, list) else (cur or {}).get(key)
        last = cur
        ok = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, ">": lambda a, b: a is not None and a > b,
              "<": lambda a, b: a is not None and a < b, "contains": lambda a, b: a is not None and b in a,
              "truthy": lambda a, b: bool(a), "falsy": lambda a, b: not a}[op](cur, value)
        if ok:
            return {"met": True, "seconds": round(time.monotonic() - t0, 1), "value": cur}
        time.sleep(interval)
    return {"met": False, "seconds": timeout, "last_value": last}


def install(cfg: Config, to: str, force: bool = False) -> dict:
    from . import mods, server
    src = bundled_mod()
    if to == "client":
        res = mods.deploy_to_client(cfg, src, force=force)
        res["warning"] = ("The game client only loads DLL mods with EasyAntiCheat off: start it with the "
                          "non-EAC launcher option. Remove the mod before playing on public servers.")
        return res
    inst = server.Instance(cfg, to)
    inst.state()
    return mods.deploy(cfg, src, inst.mods_dir, force=True)
