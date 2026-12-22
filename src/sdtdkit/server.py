"""Throwaway dedicated-server instances.

Each instance is a folder under <work_dir>/instances/<name> with its own server config, ports, user
data folder (saves, generated worlds, its own Mods) and log. Several agents can each run one at the
same time from one server install without touching each other or the user's own saves.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import quoteattr

import psutil

from . import logs, mods, telnet
from . import platform_paths as pp
from .config import Config, NotConfigured

READY = "StartGame done"
BASE_GAME_PORT = 27500
BASE_TELNET_PORT = 28500
PORT_STEP = 10

DEFAULTS = {
    "ServerVisibility": "0",
    "ServerMaxPlayerCount": "8",
    "EACEnabled": "false",
    "TelnetEnabled": "true",
    "TelnetPassword": "",
    "WebDashboardEnabled": "false",
    "EnableMapRendering": "false",
    "TerminalWindowEnabled": "false",
    "ServerAllowCrossplay": "false",
    "GameWorld": "Navezgane",
    "GameDifficulty": "1",
}


class ServerError(Exception):
    pass


# --- instance bookkeeping ----------------------------------------------------------------------

def instances_dir(cfg: Config) -> Path:
    d = cfg.work_dir / "instances"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _valid_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,40}", name):
        raise ServerError("Instance names use letters, digits, - and _ (max 41 chars).")
    return name


class Instance:
    def __init__(self, cfg: Config, name: str):
        self.cfg = cfg
        self.name = _valid_name(name)
        self.dir = instances_dir(cfg) / name
        self.state_file = self.dir / "instance.json"

    # paths
    @property
    def config_file(self) -> Path:
        return self.dir / "serverconfig.xml"

    @property
    def data_dir(self) -> Path:
        return self.dir / "data"

    @property
    def mods_dir(self) -> Path:
        return self.data_dir / "Mods"

    @property
    def log_file(self) -> Path:
        return self.dir / "logs" / "server.log"

    def exists(self) -> bool:
        return self.state_file.is_file()

    def state(self) -> dict:
        if not self.exists():
            raise ServerError(f"No instance named {self.name!r}. Create it with `7dtd-kit server create {self.name}`.")
        return json.loads(self.state_file.read_text())

    def save_state(self, st: dict):
        tmp = self.state_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(st, indent=2))
        os.replace(tmp, self.state_file)  # atomic, so a reader never sees half a file

    def process(self) -> psutil.Process | None:
        st = self.state() if self.exists() else {}
        pid = st.get("pid")
        if not pid:
            return None
        try:
            p = psutil.Process(pid)
            if p.is_running() and p.status() != psutil.STATUS_ZOMBIE and str(self.config_file) in " ".join(p.cmdline()):
                return p
        except (psutil.Error, OSError):
            pass
        return None


def _port_free(port: int) -> bool:
    # Bind the wildcard address: on Windows binding 127.0.0.1 succeeds even when a server holds 0.0.0.0:port.
    for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
        with socket.socket(socket.AF_INET, kind) as s:
            try:
                s.bind(("", port))
            except OSError:
                return False
    return True


def _allocate_ports(cfg: Config, name: str) -> tuple[int, int]:
    """Claim a port slot by creating slots/<n> atomically (mkdir), so parallel creates never share one."""
    slots = instances_dir(cfg).parent / "slots"
    slots.mkdir(exist_ok=True)
    for slot in range(1, 100):
        claim = slots / str(slot)
        if claim.exists():
            owner = (claim / "owner").read_text().strip() if (claim / "owner").is_file() else ""
            if owner and (instances_dir(cfg) / owner / "instance.json").is_file():
                continue
            shutil.rmtree(claim, ignore_errors=True)  # stale claim from a deleted or half-made instance
        game, tel = BASE_GAME_PORT + slot * PORT_STEP, BASE_TELNET_PORT + slot * PORT_STEP
        if not all(_port_free(p) for p in (game, game + 1, game + 2, tel)):
            continue
        try:
            claim.mkdir()
        except FileExistsError:
            continue
        (claim / "owner").write_text(name)
        return slot, game
    raise ServerError("No free port block found for a new instance.")


def server_dir(cfg: Config) -> Path:
    d = cfg.path("server_dir")
    if not any((d / exe).exists() for exe in pp.SERVER_EXES):
        raise NotConfigured(f"server_dir {d} has no {pp.SERVER_EXES[0]}.")
    return d


_COMMENT = re.compile(r"<!--.*?-->", re.S)


def set_properties(text: str, props: dict) -> str:
    """Set <property name=.. value=..> entries, ignoring commented-out copies (the stock config has some)."""
    for key, value in props.items():
        pat = re.compile(r'(<property\s+name="%s"\s+value=)"[^"]*"' % re.escape(key))
        comments = [m.span() for m in _COMMENT.finditer(text)]
        live = next((m for m in pat.finditer(text) if not any(a <= m.start() < b for a, b in comments)), None)
        new = quoteattr(str(value))
        if live:
            text = text[: live.start()] + live.group(1) + new + text[live.end():]
        else:
            text = text.replace("</ServerSettings>", f'\t<property name="{key}" value={new}/>\n</ServerSettings>')
    return text


def _write_config(cfg: Config, inst: Instance, props: dict):
    template = server_dir(cfg) / "serverconfig.xml"
    text = template.read_text(encoding="utf-8") if template.is_file() else "<ServerSettings>\n</ServerSettings>\n"
    inst.config_file.write_text(set_properties(text, props), encoding="utf-8")


def create(cfg: Config, name: str, world: str = "Navezgane", seed: str | None = None, size: int | None = None,
           settings: dict | None = None, bridge: bool = True, eos: bool | None = None) -> dict:
    inst = Instance(cfg, name)
    if inst.exists():
        raise ServerError(f"Instance {name!r} already exists.")
    server_dir(cfg)
    inst.dir.mkdir(parents=True)
    (inst.dir / "logs").mkdir()
    inst.mods_dir.mkdir(parents=True)
    slot, game_port = _allocate_ports(cfg, name)
    telnet_port = BASE_TELNET_PORT + slot * PORT_STEP
    props = dict(DEFAULTS)
    props.update({
        "ServerName": f"7dtd-kit {name}",
        "ServerPort": game_port,
        "TelnetPort": telnet_port,
        "UserDataFolder": str(inst.data_dir),
        "GameName": name,
        "GameWorld": world,
    })
    if world == "RWG":
        props["WorldGenSeed"] = seed or name
        props["WorldGenSize"] = size or 6144
    props.update(settings or {})
    st = {"name": name, "slot": slot, "game_port": game_port, "telnet_port": telnet_port, "world": world,
          "settings": settings or {}, "created": time.time(), "pid": None, "bridge": bridge,
          # Epic Online Services login needs the Windows credential store of a signed-in desktop; started over SSH or
          # as a service it fails ("Failed initializing cross platform user: NoLoginTicket") and the server quits.
          "eos": (not pp.IS_WINDOWS) if eos is None else eos}
    inst.save_state(st)
    _write_config(cfg, inst, props)
    return status(cfg, name)


def configure(cfg: Config, name: str, settings: dict) -> dict:
    """Change serverconfig properties of an existing (stopped) instance."""
    inst = Instance(cfg, name)
    st = inst.state()
    if inst.process():
        raise ServerError("Stop the instance before changing its settings.")
    st["settings"].update(settings)
    if "GameWorld" in settings:
        st["world"] = settings["GameWorld"]
    inst.save_state(st)
    text = inst.config_file.read_text(encoding="utf-8")
    inst.config_file.write_text(set_properties(text, settings), encoding="utf-8")
    return status(cfg, name)


def list_instances(cfg: Config) -> list[dict]:
    out = []
    for d in sorted(instances_dir(cfg).iterdir()):
        if (d / "instance.json").is_file():
            try:
                out.append(status(cfg, d.name, brief=True))
            except (ServerError, ValueError, OSError) as e:
                out.append({"name": d.name, "error": str(e)})
    return out


def shared_mods(cfg: Config) -> list[str]:
    """Mods in the server install's own Mods folder: every instance loads these too."""
    d = server_dir(cfg) / "Mods"
    return sorted(p.name for p in d.iterdir() if (p / "ModInfo.xml").is_file()) if d.is_dir() else []


def status(cfg: Config, name: str, brief: bool = False) -> dict:
    inst = Instance(cfg, name)
    st = inst.state()
    proc = inst.process()
    out = {
        "name": name,
        "running": bool(proc),
        "ready": False,
        "world": st.get("world"),
        "game_port": st["game_port"],
        "telnet_port": st["telnet_port"],
        "log": str(inst.log_file),
        "mods": sorted(p.name for p in inst.mods_dir.iterdir() if p.is_dir()) if inst.mods_dir.is_dir() else [],
    }
    if proc:
        out["pid"] = proc.pid
        out["uptime_s"] = round(time.time() - proc.create_time())
        out["ready"] = _log_has(inst.log_file, READY)
    if not brief:
        out["dir"] = str(inst.dir)
        out["data_dir"] = str(inst.data_dir)
        out["mods_dir"] = str(inst.mods_dir)
        out["shared_mods_loaded_by_every_instance"] = shared_mods(cfg)
    return out


def _log_has(path: Path, needle: str) -> bool:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return any(needle in line for line in f)
    except OSError:
        return False


# --- lifecycle --------------------------------------------------------------------------------

def _launch(cfg: Config, inst: Instance) -> subprocess.Popen:
    sdir = server_dir(cfg)
    exe = next(sdir / e for e in pp.SERVER_EXES if (sdir / e).exists())
    args = [str(exe), "-logfile", str(inst.log_file), "-quit", "-batchmode", "-nographics", "-dedicated",
            f"-configfile={inst.config_file}"]
    if not inst.state().get("eos", True):
        args.append("-crossplatform=None")
    env = dict(os.environ)
    kwargs: dict = {"cwd": str(sdir), "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    if pp.IS_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
    else:
        env["LD_LIBRARY_PATH"] = str(sdir) + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        kwargs["start_new_session"] = True
    return subprocess.Popen(args, env=env, **kwargs)


def start(cfg: Config, name: str, mod_paths: list[str] | None = None, fresh: bool = False, wait: bool = True,
          timeout: float = 900) -> dict:
    inst = Instance(cfg, name)
    st = inst.state()
    if inst.process():
        raise ServerError(f"Instance {name!r} is already running (pid {st['pid']}). Stop it first.")
    deployed = []
    for mp in mod_paths or []:
        deployed.append(mods.deploy(cfg, Path(mp), inst.mods_dir, force=True))
    stale = inst.data_dir / "AgentBridge" / "bridge.json"
    if stale.exists():
        stale.unlink()
    if st.get("bridge", True):
        from . import bridge
        try:
            mods.deploy(cfg, bridge.bundled_mod(), inst.mods_dir, force=True)
        except bridge.BridgeError as e:
            deployed.append({"warning": str(e)})
    if fresh:
        saves = inst.data_dir / "Saves"
        if saves.is_dir():
            for world in saves.iterdir():
                if (world / name).is_dir():
                    shutil.rmtree(world / name)
    if inst.log_file.exists():
        inst.log_file.replace(inst.log_file.with_name("server.prev.log"))
    proc = _launch(cfg, inst)
    st["pid"] = proc.pid
    st["started"] = time.time()
    inst.save_state(st)
    result = {"name": name, "pid": proc.pid, "deployed": deployed, "log": str(inst.log_file)}
    if not wait:
        return result
    return {**result, **wait_ready(cfg, name, timeout, proc)}


def wait_ready(cfg: Config, name: str, timeout: float = 900, proc: subprocess.Popen | None = None) -> dict:
    """Follow the log until the world is up, the process dies, or time runs out."""
    inst = Instance(cfg, name)
    t0 = time.monotonic()
    offset = 0
    while time.monotonic() - t0 < timeout:
        if inst.log_file.exists():
            new, offset = logs.read(inst.log_file, offset)
            if any(READY in e.message for e in new):
                return {"ready": True, "seconds": round(time.monotonic() - t0, 1), **_startup_summary(inst)}
        alive = proc.poll() is None if proc else bool(inst.process())
        if not alive:
            summary = _startup_summary(inst)
            if any("Failed initializing cross platform user" in p["message"] for p in summary["problems"]):
                summary["hint"] = ("The Epic Online Services login failed, so the server quit before loading a world. "
                                   "This isn't about the mods. Make an instance without it: `7dtd-kit server create "
                                   "<name> --no-eos`.")
            return {"ready": False, "exited": True, "seconds": round(time.monotonic() - t0, 1), **summary}
        time.sleep(1)
    return {"ready": False, "timed_out": True, "seconds": timeout, **_startup_summary(inst),
            "hint": "Still loading? World generation (GameWorld=RWG) can take several minutes the first time. "
                    "Call `server wait` again or read the log."}


def _startup_summary(inst: Instance) -> dict:
    entries, _ = logs.read(inst.log_file) if inst.log_file.exists() else ([], 0)
    out = _summary(entries)
    if not any(READY in e.message for e in entries):
        out["log_tail"] = [e.text() for e in entries[-25:]]
    return out


def _summary(entries: list[logs.Entry]) -> dict:
    loaded = [f"{m.group(1)} {m.group(2)}" for e in entries if (m := logs.LOADED_MOD.match(e.message))]
    probs = logs.dedupe(logs.problems(entries))
    return {"mods_loaded": loaded, "problems": probs[:40], "problem_count": len(probs)}


def stop(cfg: Config, name: str, timeout: float = 90) -> dict:
    inst = Instance(cfg, name)
    st = inst.state()
    proc = inst.process()
    if not proc:
        st["pid"] = None
        inst.save_state(st)
        return {"name": name, "stopped": True, "was_running": False}
    how = "shutdown command"
    try:
        telnet.run_commands(st["telnet_port"], ["shutdown"], password=_telnet_password(st), quiet=0.5, max_wait=5)
    except telnet.ConsoleError:
        how = "terminate (console unreachable)"
        proc.terminate()
    try:
        proc.wait(timeout)
    except psutil.TimeoutExpired:
        how += ", then kill after timeout"
        proc.kill()
        proc.wait(10)
    st["pid"] = None
    inst.save_state(st)
    return {"name": name, "stopped": True, "how": how}


def delete(cfg: Config, name: str) -> dict:
    inst = Instance(cfg, name)
    st = inst.state()
    if inst.process():
        raise ServerError("Stop the instance first.")
    shutil.rmtree(inst.dir)
    shutil.rmtree(instances_dir(cfg).parent / "slots" / str(st.get("slot")), ignore_errors=True)
    return {"deleted": name}


def console(cfg: Config, name: str, commands: list[str], **kw) -> list[dict]:
    inst = Instance(cfg, name)
    st = inst.state()
    if not inst.process():
        raise ServerError(f"Instance {name!r} is not running.")
    return telnet.run_commands(st["telnet_port"], commands, password=_telnet_password(st), **kw)


def _telnet_password(st: dict) -> str:
    return str((st.get("settings") or {}).get("TelnetPassword", ""))


def log(cfg: Config, name: str, tail: int = 80, problems_only: bool = False, grep: str | None = None,
        include_noise: bool = False, previous: bool = False) -> dict:
    inst = Instance(cfg, name)
    path = inst.log_file.with_name("server.prev.log") if previous else inst.log_file
    if not path.exists():
        raise ServerError(f"No log at {path}.")
    entries, _ = logs.read(path)
    if not include_noise:
        entries = [e for e in entries if not e.is_noise]
    if problems_only:
        return {"log": str(path), "problems": logs.dedupe(logs.problems(entries))}
    if grep:
        rx = re.compile(grep, re.I)
        entries = [e for e in entries if rx.search(e.message) or any(rx.search(x) for x in e.extra)]
    # A grep hit is shown whole: the matching line may be deep in an exception's trace.
    lines = [e.text(len(e.extra)) if grep else e.text() for e in entries[-tail:]]
    return {"log": str(path), "lines": lines, "total_entries": len(entries)}


# --- install ----------------------------------------------------------------------------------

STEAMCMD_WINDOWS_ZIP = "https://steamcdn-a.akamaihd.net/client/installer/steamcmd.zip"


def _bootstrap_steamcmd(work_dir: Path) -> str | None:
    """On Windows steamcmd is a zip Valve hosts; fetch it into the kit's folder rather than asking the user."""
    if not pp.IS_WINDOWS:
        return None
    exe = work_dir / "steamcmd" / "steamcmd.exe"
    if not exe.is_file():
        import io
        import urllib.request
        import zipfile
        exe.parent.mkdir(parents=True, exist_ok=True)
        data = urllib.request.urlopen(STEAMCMD_WINDOWS_ZIP, timeout=60).read()
        zipfile.ZipFile(io.BytesIO(data)).extractall(exe.parent)
        # The first run only updates steamcmd itself and relaunches, dropping any commands; get that out of the way.
        subprocess.run([str(exe), "+quit"], capture_output=True)
    return str(exe)


def install(target: Path, branch: str | None = None, steamcmd: str | None = None, work_dir: Path | None = None) -> dict:
    """Install or update the dedicated server (app 294420, anonymous login) with steamcmd."""
    exe = steamcmd or shutil.which("steamcmd") or (_bootstrap_steamcmd(work_dir) if work_dir else None)
    if not exe:
        raise ServerError("steamcmd is not installed. Get it from https://developer.valvesoftware.com/wiki/SteamCMD "
                          "(on Arch: the steamcmd AUR package).")
    target.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "+force_install_dir", str(target.resolve()), "+login", "anonymous", "+app_update", pp.SERVER_APPID]
    if branch:
        cmd += ["-beta", branch]
    cmd += ["validate", "+quit"]
    for _attempt in range(2):  # steamcmd sometimes self-updates and exits before doing the work
        p = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
        ok = any((target / e).exists() for e in pp.SERVER_EXES)
        if ok:
            break
    return {"ok": ok, "dir": str(target), "command": " ".join(cmd), "output_tail": (p.stdout + p.stderr).splitlines()[-15:]}

