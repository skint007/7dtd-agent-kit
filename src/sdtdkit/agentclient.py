"""A game client the agent owns: launched hidden (headless gamescope on Linux), with its own user data folder
(and Proton prefix), so its saves, settings and the AgentBridge never touch the player's own game.

The kit drives it through the AgentBridge: `bridge call agent <method>`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import psutil

from . import bridge, mods, vdf
from . import platform_paths as pp
from .config import Config, NotConfigured


class ClientError(Exception):
    pass


def home(cfg: Config) -> Path:
    d = cfg.work_dir / "agent-client"
    for sub in ("data/Mods", "logs", "shots"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


def data_dir(cfg: Config) -> Path:
    return home(cfg) / "data"


def _state_file(cfg: Config) -> Path:
    return home(cfg) / "state.json"


def _state(cfg: Config) -> dict:
    f = _state_file(cfg)
    return json.loads(f.read_text()) if f.is_file() else {}


def _save_state(cfg: Config, st: dict):
    f = _state_file(cfg)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    os.replace(tmp, f)


def _kind(cfg: Config) -> str:
    kind = cfg.client.get("kind")
    if not kind:
        from .detect import client_kind
        kind = client_kind(cfg.path("client_dir"))
    if not kind:
        raise NotConfigured("client_kind is unknown; run setup.")
    return kind


def game_path(cfg: Config, p: Path) -> str:
    """A path as the game sees it: Proton maps the Linux root to drive Z:."""
    return f"Z:{p}" if _kind(cfg) == "proton" else str(p)


# --- Proton plumbing (Linux, Windows build) -------------------------------------------------------

PROTON_DIRS = {
    "proton_hotfix": ["Proton Hotfix"],
    "proton_experimental": ["Proton - Experimental"],
}


def _libraries() -> list[Path]:
    from .detect import steam_libraries
    return [lib["path"] for lib in steam_libraries()]


def _steam_root() -> Path:
    roots = pp.steam_roots()
    if not roots:
        raise ClientError("No Steam install found; the Proton client needs the Steam client installed and running.")
    return roots[0]


def _proton_dir(cfg: Config) -> Path:
    override = cfg.tool("proton")
    if override:
        return Path(override)
    name = None
    for root in pp.steam_roots():
        conf = root / "config/config.vdf"
        if conf.is_file():
            data = vdf.load(conf)
            mapping = _find_key(data, "CompatToolMapping") or {}
            entry = mapping.get(pp.CLIENT_APPID) or mapping.get("0") or {}
            name = entry.get("name") or name
            if name:
                break
    candidates = list(PROTON_DIRS.get(name or "", []))
    if name and name.startswith("proton_") and name[7:].replace("_", "").isdigit():
        candidates.append(f"Proton {name[7:].replace('_', '.')}" + ("" if "." in name[7:].replace("_", ".") else ".0"))
    candidates += ["Proton Hotfix", "Proton - Experimental"]
    for lib in _libraries():
        for c in candidates:
            d = lib / "steamapps/common" / c
            if (d / "proton").is_file():
                return d
    raise ClientError(f"Could not find the Proton build Steam uses for 7 Days to Die ({name or 'unknown'}). "
                      "Set it with `7dtd-kit setup write --set tools.proton=<folder with the proton script>`.")


def _find_key(d: dict, key: str):
    for k, v in d.items():
        if k == key:
            return v
        if isinstance(v, dict):
            found = _find_key(v, key)
            if found is not None:
                return found
    return None


def _runtime_entry(proton: Path) -> Path | None:
    manifest = proton / "toolmanifest.vdf"
    appid = vdf.load(manifest).get("manifest", {}).get("require_tool_appid") if manifest.is_file() else None
    if not appid:
        return None
    for lib in _libraries():
        acf = lib / "steamapps" / f"appmanifest_{appid}.acf"
        if acf.is_file():
            inst = vdf.load(acf).get("AppState", {}).get("installdir")
            entry = lib / "steamapps/common" / inst / "_v2-entry-point"
            if entry.is_file():
                return entry
    raise ClientError(f"Proton needs the Steam Linux Runtime (app {appid}); install it from Steam (it installs with the game normally).")


def command(cfg: Config, hidden: bool = True, width: int = 1280, height: int = 720) -> tuple[list[str], dict]:
    client = cfg.path("client_dir")
    kind = _kind(cfg)
    h = home(cfg)
    args = ["-skipintro", "-SkipNewsScreen=true", f"-UserDataFolder={game_path(cfg, h / 'data')}",
            "-logfile", game_path(cfg, h / "logs" / "client.log"),
            "-screen-fullscreen", "0", "-screen-width", str(width), "-screen-height", str(height)]
    env = dict(os.environ)
    env.update({"SteamAppId": pp.CLIENT_APPID, "SteamGameId": pp.CLIENT_APPID})
    if kind == "windows":
        # No hidden mode on Windows: the game needs a desktop session and its window shows. It keeps its settings in the
        # registry, shared with the player's own game, unless told to use a file in the user data folder.
        return [str(client / "7DaysToDie.exe"), *args, "-PlayerPrefsFile=true"], env
    if kind == "linux":
        cmd = [str(client / "7DaysToDie.x86_64"), *args]
    elif kind == "proton":
        proton = _proton_dir(cfg)
        runtime = _runtime_entry(proton)
        libs = _libraries()
        env.update({
            "STEAM_COMPAT_CLIENT_INSTALL_PATH": str(_steam_root()),
            "STEAM_COMPAT_DATA_PATH": str(h / "prefix"),
            "STEAM_COMPAT_APP_ID": pp.CLIENT_APPID,
            "STEAM_COMPAT_INSTALL_PATH": str(client),
            "STEAM_COMPAT_TOOL_PATHS": ":".join([str(proton)] + ([str(runtime.parent)] if runtime else [])),
            "STEAM_COMPAT_LIBRARY_PATHS": ":".join(str(lib / "steamapps") for lib in libs),
            # The runtime container only sees what it is told about: the libraries and our own folders.
            "PRESSURE_VESSEL_FILESYSTEMS_RW": ":".join([str(lib) for lib in libs] + [str(h)]),
        })
        (h / "prefix").mkdir(exist_ok=True)
        inner = [str(proton / "proton"), "waitforexitandrun", str(client / "7DaysToDie.exe"), *args]
        cmd = ([str(runtime), "--verb=waitforexitandrun", "--"] if runtime else []) + inner
    else:
        raise ClientError(f"Launching a {kind} client is not supported yet.")
    if hidden and not pp.IS_WINDOWS:
        gs = shutil.which("gamescope")
        if not gs:
            raise ClientError("A hidden client needs gamescope (headless backend). Install it (e.g. `pacman -S gamescope`) "
                              "or launch with hidden=false.")
        cmd = [gs, "--backend", "headless", "-W", str(width), "-H", str(height), "-w", str(width), "-h", str(height),
               "-r", "30", "--", *cmd]
    return cmd, env


# --- lifecycle --------------------------------------------------------------------------------------

def _proc(cfg: Config) -> psutil.Process | None:
    pid = _state(cfg).get("pid")
    if not pid:
        return None
    try:
        p = psutil.Process(pid)
        if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
            return p
    except psutil.Error:
        pass
    return None


def running(cfg: Config) -> bool:
    return _proc(cfg) is not None


def _bridge_ready(cfg: Config) -> bool:
    try:
        bridge.call(cfg, "agent", "client_state", timeout=5)
        return True
    except Exception:  # not up yet
        return False


MUTE_SINK = "7dtd_kit_silent"


def _silent_sink() -> str | None:
    """A PulseAudio/PipeWire null sink, so a hidden client never plays through the user's speakers."""
    pactl = shutil.which("pactl")
    if not pactl or pp.IS_WINDOWS:
        return None
    sinks = subprocess.run([pactl, "list", "short", "sinks"], capture_output=True, text=True).stdout
    if MUTE_SINK not in sinks:
        r = subprocess.run([pactl, "load-module", "module-null-sink", f"sink_name={MUTE_SINK}",
                            f"sink_properties=device.description={MUTE_SINK}"], capture_output=True, text=True)
        if r.returncode != 0:
            return None
    return MUTE_SINK


def launch(cfg: Config, hidden: bool = True, width: int = 1280, height: int = 720, timeout: float = 240,
           sound: bool = False) -> dict:
    if running(cfg):
        if _bridge_ready(cfg):
            return {"already_running": True, **status(cfg)}
        stop(cfg)
    if mods.client_running():
        # Two copies of the same Steam game on one account: Steam may refuse or the player gets kicked.
        note = "The player's own game is running; Steam may not allow a second copy."
    else:
        note = None
    mods.deploy(cfg, bridge.bundled_mod(), data_dir(cfg) / "Mods", force=True)
    info = data_dir(cfg) / "AgentBridge" / "bridge.json"
    if info.exists():
        info.unlink()
    cmd, env = command(cfg, hidden, width, height)
    sink = None if sound else _silent_sink()
    if sink:
        env["PULSE_SINK"] = sink
    log = open(home(cfg) / "logs" / "launcher.log", "w")
    kwargs: dict = {"env": env, "stdout": log, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL,
                    "cwd": str(cfg.path("client_dir"))}
    if pp.IS_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kwargs)
    _save_state(cfg, {"pid": proc.pid, "hidden": hidden, "started": time.time(), "size": [width, height]})
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if proc.poll() is not None:
            tail = (home(cfg) / "logs" / "launcher.log").read_text(errors="replace").splitlines()[-15:]
            raise ClientError(f"The client exited during start-up (code {proc.returncode}). Launcher output:\n" + "\n".join(tail))
        if info.is_file() and _bridge_ready(cfg):
            if not sound:
                try:
                    bridge.call(cfg, "agent", "audio", {"volume": 0}, timeout=10)  # saved in the agent's own settings
                except bridge.BridgeError:
                    pass
            out = {"launched": True, "hidden": hidden and not pp.IS_WINDOWS, "seconds": round(time.monotonic() - t0, 1), **status(cfg)}
            if note:
                out["note"] = note
            return out
        time.sleep(2)
    raise ClientError(f"The bridge did not answer within {timeout:.0f} s. See {home(cfg) / 'logs'}.")


def status(cfg: Config) -> dict:
    out: dict = {"running": running(cfg), "data_dir": str(data_dir(cfg)), "log": str(home(cfg) / "logs" / "client.log")}
    if out["running"]:
        try:
            out["state"] = bridge.call(cfg, "agent", "client_state", timeout=10)
        except Exception as e:  # still starting, or stuck
            out["bridge"] = str(e)
    return out


def _kill_tree(p: psutil.Process):
    procs = [p] + p.children(recursive=True)
    for q in procs:
        try:
            q.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=10)
    for q in alive:
        try:
            q.kill()
        except psutil.Error:
            pass


def stop(cfg: Config, timeout: float = 40) -> dict:
    p = _proc(cfg)
    how = "not running"
    try:
        if p:
            how = "quit"
            try:
                bridge.call(cfg, "agent", "quit", timeout=5)
            except Exception:
                how = "terminate"
            p.wait(timeout)
    except psutil.TimeoutExpired:
        how += ", then terminated after timeout"
        _kill_tree(p)
    except BaseException:               # the kit itself is being stopped: no time to wait, but don't leave the game behind
        _kill_tree(p)
        raise
    finally:
        # Under Proton a wineserver for our prefix can outlive the game and block the next launch.
        prefix = str(home(cfg) / "prefix")
        for q in psutil.process_iter(["name"]):
            if q.info["name"] == "wineserver":
                try:
                    if q.environ().get("STEAM_COMPAT_DATA_PATH") == prefix:
                        q.kill()
                except psutil.Error:
                    pass
        st = _state(cfg)
        st["pid"] = None
        _save_state(cfg, st)
    return {"stopped": True, "how": how}


# --- getting into a world -------------------------------------------------------------------------

def _wait(cfg: Config, pred, timeout: float, what: str, interval: float = 2) -> dict:
    t0 = time.monotonic()
    last: dict = {}
    while time.monotonic() - t0 < timeout:
        try:
            last = bridge.call(cfg, "agent", "client_state", timeout=10)
            if pred(last):
                return last
        except bridge.BridgeError:
            pass
        time.sleep(interval)
    raise ClientError(f"Timed out after {timeout:.0f} s waiting for {what}. Last state: {json.dumps(last)[:600]}")


def _main_menu(cfg: Config, timeout: float = 180) -> dict:
    """Wait for the main menu, or a world the client is already in. The game opens its EULA window on every start and
    shuts it again by itself when the player has accepted the latest version, so only one they haven't stops us. Declining
    shuts it too, and leads to the main menu all the same."""
    def there(s: dict) -> bool:
        if s.get("in_world"):
            return True
        menu = bool(s.get("main_menu_ready"))
        if (menu or "windowEula" in (s.get("open_windows") or [])) and not bridge.call(
                cfg, "agent", "call", {"path": "GameManager.HasAcceptedLatestEula"}, timeout=10).get("result"):
            raise ClientError("The game is showing its EULA in the agent client's fresh profile. Ask the user to accept it "
                              "(they agreed to it for their own game). Then, with the client running (`7dtd-kit client launch` "
                              "starts it): 7dtd-kit bridge call agent ui_set "
                              "'{\"window\": \"windowEula\", \"path\": \"textScroll/scrollbar\", \"value\": 1}' and 7dtd-kit bridge call "
                              "agent ui_press '{\"window\": \"windowEula\", \"path\": \"btnAccept\"}'. "
                              "If the window is gone, `7dtd-kit client stop` and start again to see it.")
        return menu
    return _wait(cfg, there, timeout, "the main menu (the game stops before it when Steam isn't signed in on this machine, "
                                      "such as when the player signed in on another one: ask them, don't sign in for them)")


# What GameUtils.StartSinglePrefabEditing sets before it starts the game: (GamePrefs getter, name, value).
EDITOR_PREFS = (("GetString", "SandboxPreset", ""), ("GetString", "SandboxCode", ""), ("GetString", "GameWorld", "Empty"),
                ("GetInt", "GameWorldLocationType", 4), ("GetString", "GameMode", "GameModeEditWorld"),
                ("GetString", "GameName", "PrefabEditor"), ("GetInt", "GameSaveStorageType", 0), ("GetInt", "GameDifficulty", 1),
                ("GetInt", "ServerVisibility", 0))


def prefab_editor(cfg: Config, timeout: float = 150) -> dict:
    """Start the agent's client in the game's Prefab Editor, offline. The game's own `prefabeditor` command hosts it
    online: a lobby the player's Steam friends can see and join."""
    launch(cfg)
    _main_menu(cfg)

    def call(path, *args):
        return bridge.call(cfg, "agent", "call", {"path": path, "args": list(args)}, timeout=30).get("result")
    for get, name, value in EDITOR_PREFS:
        call("GamePrefs.Set", name, value)
        now = call(f"GamePrefs.{get}", name)
        if (now or "") != value and now != value:
            raise ClientError(f"Could not set up the Prefab Editor: {name} is {now!r} instead of {value!r}.")
    call("ConnectionManager.Instance.StartServers", "", True)

    def ready(s: dict) -> bool:
        if not s.get("in_world") or "loadingScreen" in (s.get("open_windows") or []):
            return False
        # The editor opens the last prefab a second after it starts, or a new one. Before that it could replace ours.
        return bool(bridge.call(cfg, "agent", "call", {"path": "PrefabEditModeManager.Instance.IsActive"}, timeout=10).get("result")
                    and bridge.call(cfg, "agent", "inspect", {"path": "PrefabEditModeManager.Instance.VoxelPrefab"}, timeout=10).get("value"))
    return _wait(cfg, ready, timeout, "the Prefab Editor", interval=1)


def play(cfg: Config, world: str = "Navezgane", name: str = "AgentTest", fresh: bool = False,
         connect: str | None = None, hidden: bool = True, timeout: float = 300) -> dict:
    """Launch if needed, get into a world (local game or a server), spawn, and return once input works."""
    if not running(cfg) or not _bridge_ready(cfg):
        launch(cfg, hidden=hidden)
    st = _main_menu(cfg)
    if st.get("in_world"):
        bridge.call(cfg, "agent", "game_exit")
        _wait(cfg, lambda s: s.get("main_menu_ready"), 90, "the main menu after leaving the world")
    if connect:
        host, port = _resolve_connect(cfg, connect)
        bridge.call(cfg, "agent", "game_connect", {"host": host, "port": port})
    else:
        bridge.call(cfg, "agent", "game_load", {"world": world, "name": name, "fresh": fresh})
    st = _wait(cfg, lambda s: s.get("waiting_for_spawn") or (s.get("player") or {}).get("spawned"), timeout,
               "the spawn screen", interval=3)
    if st.get("waiting_for_spawn"):
        bridge.call(cfg, "agent", "spawn_player", {"method": "random"})
    st = _wait(cfg, lambda s: (s.get("player") or {}).get("spawned") and s.get("player_input_enabled"), 90,
               "the player to spawn with input enabled")
    return {"in_world": True, "player": st.get("player"), "open_windows": st.get("open_windows")}


def _resolve_connect(cfg: Config, target: str) -> tuple[str, int]:
    if ":" in target:
        host, port = target.rsplit(":", 1)
        return host, int(port)
    from . import server
    st = server.Instance(cfg, target).state()
    return "127.0.0.1", int(st["game_port"])


def screenshot(cfg: Config, out: str | None = None, timeout: float = 10) -> dict:
    target = Path(out).expanduser().resolve() if out else home(cfg) / "shots" / f"shot-{time.strftime('%Y%m%d-%H%M%S')}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    bridge.call(cfg, "agent", "screenshot", {"path": game_path(cfg, target)})
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if target.is_file() and target.stat().st_size > 0:
            time.sleep(0.3)  # let the write finish
            return {"image": str(target)}
        time.sleep(0.25)
    raise ClientError("The game did not write the screenshot (is the client rendering?).")

