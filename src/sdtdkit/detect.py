"""Find the game, the dedicated server, the game's data folder and helper tools without asking anyone.

Every finding carries `evidence` (why we think so) and `confidence` so the agent can decide what
to confirm with the user. Nothing here writes anywhere.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import platform_paths as pp
from . import vdf

SKIP_DIRS = {
    "proc", "sys", "dev", "run", "tmp", "node_modules", ".git", ".cache", "__pycache__", "Windows",
    "$Recycle.Bin", "System Volume Information", "compatdata", "shadercache", "lost+found", ".npm",
    ".cargo", ".rustup", "go", ".local/share/Trash",
}


def _finding(value, confidence: str, evidence: str, candidates=None) -> dict:
    out = {"value": str(value) if value is not None else None, "confidence": confidence, "evidence": evidence}
    if candidates:
        out["candidates"] = candidates
    return out


def _key(p: Path) -> str:
    # Windows paths are case-insensitive, and libraryfolders.vdf often lowercases them.
    return os.path.normcase(os.path.normpath(str(p)))


def steam_libraries() -> list[dict]:
    libs: dict[str, dict] = {}
    for root in pp.steam_roots():
        for vdf_path in (root / "steamapps/libraryfolders.vdf", root / "config/libraryfolders.vdf"):
            if not vdf_path.is_file():
                continue
            data = vdf.load(vdf_path).get("libraryfolders", {})
            for entry in data.values():
                if isinstance(entry, dict) and entry.get("path"):
                    p = Path(entry["path"])
                    libs.setdefault(_key(p), {"path": p, "apps": set(), "source": str(vdf_path)})
                    libs[_key(p)]["apps"] |= set((entry.get("apps") or {}).keys())
        libs.setdefault(_key(root), {"path": root, "apps": set(), "source": "steam root"})
    return [v for v in libs.values() if (v["path"] / "steamapps").is_dir()]


def _install_from_manifest(lib: Path, appid: str) -> Path | None:
    manifest = lib / "steamapps" / f"appmanifest_{appid}.acf"
    if not manifest.is_file():
        return None
    installdir = vdf.load(manifest).get("AppState", {}).get("installdir")
    if installdir and (lib / "steamapps/common" / installdir).is_dir():
        return lib / "steamapps/common" / installdir
    return None


def _walk_for(names: list[str], roots: list[Path], max_depth: int, budget_s: float) -> list[Path]:
    """Breadth-first search for files with one of `names`, bounded by depth and time."""
    found: list[Path] = []
    deadline = time.monotonic() + budget_s
    queue = [(r, 0) for r in roots]
    seen: set = set()
    while queue and time.monotonic() < deadline:
        d, depth = queue.pop(0)
        try:
            key = d.resolve()
            if key in seen:
                continue
            seen.add(key)
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            if e.name in names:
                found.append(d)
            elif depth < max_depth and e.is_dir(follow_symlinks=False) and e.name not in SKIP_DIRS:
                queue.append((Path(e.path), depth + 1))
    return found


def detect_client(libs: list[dict]) -> tuple[dict, Path | None, Path | None]:
    hits = []
    for lib in libs:
        inst = _install_from_manifest(lib["path"], pp.CLIENT_APPID)
        if inst:
            hits.append((inst, lib["path"], f"Steam library {lib['path']} (appmanifest_{pp.CLIENT_APPID}.acf)"))
    if not hits:
        for lib in libs:
            inst = lib["path"] / "steamapps/common" / pp.CLIENT_FOLDER
            if pp.managed_dir(inst):
                hits.append((inst, lib["path"], f"folder in Steam library {lib['path']}"))
    if not hits:
        return _finding(None, "none", "No Steam library lists 7 Days to Die (app 251570)."), None, None
    inst, lib, why = hits[0]
    conf = "high" if len(hits) == 1 and "appmanifest" in why else "medium"
    return _finding(inst, conf, why, [str(h[0]) for h in hits] if len(hits) > 1 else None), inst, lib


def client_kind(client: Path | None) -> str | None:
    if client is None:
        return None
    if (client / "7DaysToDie.x86_64").exists():
        return "linux"
    if (client / "7DaysToDie.app").exists():
        return "macos"
    if (client / "7DaysToDie.exe").exists():
        return "windows" if pp.IS_WINDOWS else "proton"
    return None


def detect_client_data(kind: str | None, lib: Path | None) -> dict:
    if kind == "proton" and lib is not None:
        p = pp.proton_data_dir(lib)
        if p.is_dir():
            return _finding(p, "high", "Proton prefix of app 251570 (the Windows build runs under Proton here)")
        return _finding(p, "low", "Expected Proton prefix path; it does not exist yet (start the game once)")
    p = pp.client_data_dir_native()
    if p.is_dir():
        return _finding(p, "high", "The game's default user data folder for this OS")
    return _finding(p, "low", "Default user data folder for this OS; it does not exist yet (start the game once)")


def detect_client_logs(data_dir: str | None, kind: str | None) -> dict:
    candidates = []
    if data_dir:
        candidates.append(Path(data_dir) / "logs")
    if kind == "linux":
        candidates.append(pp.HOME / ".config/unity3d/The Fun Pimps/7 Days To Die")
    for c in candidates:
        if c.is_dir() and any(c.glob("output_log*")) or (c / "Player.log").exists():
            return _finding(c, "high", "Holds the game client's output logs")
    if candidates:
        return _finding(candidates[0], "low", "Expected log folder; no logs there yet")
    return _finding(None, "none", "Unknown without a client data folder")


def detect_server(libs: list[dict], client: Path | None, deep: bool) -> dict:
    hits: list[tuple[Path, str]] = []
    for lib in libs:
        inst = _install_from_manifest(lib["path"], pp.SERVER_APPID)
        if inst:
            hits.append((inst, f"Steam library {lib['path']} (appmanifest_{pp.SERVER_APPID}.acf)"))
    if deep:
        for d in _walk_for(pp.SERVER_EXES, pp.server_scan_roots(), max_depth=4, budget_s=12):
            if not any(d.resolve() == h[0].resolve() for h in hits):
                why = "found by searching the disk"
                if (d / "steamapps" / f"appmanifest_{pp.SERVER_APPID}.acf").exists():
                    why += " (steamcmd install with its own app manifest)"
                hits.append((d, why))
    if not hits:
        hint = "No dedicated server found. `7dtd-kit server install --dir <folder>` installs one with steamcmd (anonymous login)."
        return _finding(None, "none", hint)

    def rank(h):
        d, why = h
        return (0 if "appmanifest" in why else 1, -_mtime(d / pp.SERVER_EXES[0]))

    hits.sort(key=rank)
    conf = "high" if len(hits) == 1 else "medium"
    ev = hits[0][1]
    if len(hits) > 1:
        ev += f"; {len(hits) - 1} other copies found (listed in candidates)"
    return _finding(hits[0][0], conf, ev, [str(h[0]) for h in hits] if len(hits) > 1 else None)


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


VERSION_RE = re.compile(r"INF Version: (V [\d.]+ \(b\d+\))")


def version_from_logs(log_dir: str | Path | None) -> tuple[str | None, str | None]:
    if not log_dir:
        return None, None
    logs = sorted(Path(log_dir).glob("output_log*"), key=_mtime, reverse=True)
    for log in logs[:3]:
        try:
            with open(log, encoding="utf-8", errors="replace") as f:
                for _, line in zip(range(200), f):
                    m = VERSION_RE.search(line)
                    if m:
                        return m.group(1), str(log)
        except OSError:
            continue
    return None, None


def _run(cmd: list[str], env=None, timeout=20) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def detect_tools() -> dict:
    tools: dict[str, dict] = {}
    dotnet = shutil.which("dotnet")
    sdks = []
    if dotnet:
        _, out = _run([dotnet, "--list-sdks"])
        sdks = [line.split()[0] for line in out.splitlines() if line and line[0].isdigit()]
    tools["dotnet"] = {"path": dotnet, "sdks": sdks, "needed_for": "building C# mods and the AgentBridge mod"}

    ilspy = shutil.which("ilspycmd") or _first_existing([pp.HOME / ".dotnet/tools/ilspycmd", pp.HOME / ".dotnet/tools/ilspycmd.exe"])
    roll_forward = False
    if ilspy:
        code, out = _run([str(ilspy), "--version"])
        if code != 0 and ".NET" in out:
            code, out = _run([str(ilspy), "--version"], env={**os.environ, "DOTNET_ROLL_FORWARD": "Major"})
            roll_forward = code == 0
        if code != 0:
            ilspy = None
    tools["ilspycmd"] = {
        "path": str(ilspy) if ilspy else None,
        "roll_forward": roll_forward,
        "needed_for": "decompiling the game (install: dotnet tool install -g ilspycmd)",
    }
    for name, why in (
        ("steamcmd", "installing or updating the dedicated server"),
        ("blender", "textured POI renders and custom block models (props)"),
        ("codex", "generated panel artwork for props (Codex image generation)"),
        ("uv", "running the kit and its Python helpers"),
        ("git", "version control"),
    ):
        tools[name] = {"path": shutil.which(name), "needed_for": why}
    return tools


def _first_existing(paths):
    for p in paths:
        if Path(p).exists():
            return p
    return None


def find_mod_folders(start: Path, max_depth: int = 3) -> list[str]:
    out = []
    for d in _walk_for(["ModInfo.xml"], [start], max_depth=max_depth, budget_s=4):
        out.append(str(d))
    return sorted(out)


def detect(deep: bool = True, project_dir: Path | None = None) -> dict:
    libs = steam_libraries()
    client_f, client, lib = detect_client(libs)
    kind = client_kind(client)
    data_f = detect_client_data(kind, lib)
    logs_f = detect_client_logs(data_f["value"], kind)
    server_f = detect_server(libs, client, deep)
    version, version_src = version_from_logs(logs_f["value"])
    findings = {
        "client_dir": client_f,
        "client_kind": _finding(kind, "high" if kind else "none", "From the executables in the client folder"),
        "client_data_dir": data_f,
        "client_log_dir": logs_f,
        "server_dir": server_f,
        "work_dir": _finding(pp.default_work_dir(), "default", "Where the kit keeps test server instances and scratch files"),
        "cache_dir": _finding(pp.default_cache_dir(), "default", "Where the kit caches decompiled source and vanilla data indexes"),
    }
    confirm = [k for k, v in findings.items() if v["confidence"] in ("medium", "low", "none", "default")]
    return {
        "platform": pp.platform_name(),
        "steam_libraries": [str(lib["path"]) for lib in libs],
        "findings": findings,
        "game_version": {"value": version, "source": version_src},
        "tools": detect_tools(),
        "mod_folders": find_mod_folders(project_dir) if project_dir else [],
        "ask_user_about": confirm,
    }
