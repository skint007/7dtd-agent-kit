"""Where things live by default on each operating system."""

from __future__ import annotations

import os
import sys
from pathlib import Path

CLIENT_APPID = "251570"
SERVER_APPID = "294420"
CLIENT_FOLDER = "7 Days To Die"
SERVER_FOLDER = "7 Days to Die Dedicated Server"

IS_WINDOWS = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
HOME = Path.home()


def platform_name() -> str:
    return "windows" if IS_WINDOWS else "macos" if IS_MAC else "linux"


def config_dir() -> Path:
    if IS_WINDOWS:
        return Path(os.environ.get("APPDATA", HOME / "AppData/Roaming")) / "7dtd-kit"
    if IS_MAC:
        return HOME / "Library/Application Support/7dtd-kit"
    return Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "7dtd-kit"


def default_work_dir() -> Path:
    if IS_WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA", HOME / "AppData/Local")) / "7dtd-kit"
    if IS_MAC:
        return HOME / "Library/Application Support/7dtd-kit/work"
    return Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share")) / "7dtd-kit"


def default_cache_dir() -> Path:
    if IS_WINDOWS:
        return default_work_dir() / "cache"
    if IS_MAC:
        return HOME / "Library/Caches/7dtd-kit"
    return Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "7dtd-kit"


def steam_roots() -> list[Path]:
    """Folders that may hold a Steam client install (the one with steamapps/libraryfolders.vdf)."""
    roots: list[Path] = []
    if IS_WINDOWS:
        try:
            import winreg

            for hive, key, name in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        roots.append(Path(winreg.QueryValueEx(k, name)[0]))
                except OSError:
                    pass
        except ImportError:
            pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(env):
                roots.append(Path(os.environ[env]) / "Steam")
    elif IS_MAC:
        roots.append(HOME / "Library/Application Support/Steam")
    else:
        roots += [
            HOME / ".local/share/Steam",
            HOME / ".steam/steam",
            HOME / ".steam/root",
            HOME / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
            HOME / "snap/steam/common/.local/share/Steam",
        ]
    seen, out = set(), []
    for r in roots:
        try:
            key = r.resolve()
        except OSError:
            continue
        if key not in seen and (r / "steamapps").is_dir():
            seen.add(key)
            out.append(r)
    return out


def server_scan_roots() -> list[Path]:
    """Places a steamcmd-installed dedicated server commonly ends up."""
    if IS_WINDOWS:
        roots = [Path(f"{d}:/") for d in "CDEFGHIJ" if Path(f"{d}:/").exists()]
        return roots + [HOME]
    roots = [HOME, Path("/opt"), Path("/srv"), Path("/mnt"), Path("/media"), Path("/data"), Path("/games")]
    # Extra disks mounted straight under / (e.g. /games, /storage) are common homes for game servers.
    try:
        with open("/proc/mounts") as f:
            for line in f:
                mnt = line.split()[1]
                if mnt.count("/") == 1 and mnt not in ("/", "/boot", "/proc", "/sys", "/dev", "/run", "/tmp", "/efi"):
                    roots.append(Path(mnt))
    except OSError:
        pass
    return [r for r in dict.fromkeys(roots) if r.is_dir()]


def client_data_dir_native() -> Path:
    """The game's own user data folder (saves, logs, generated worlds, user Mods) for a native client."""
    if IS_WINDOWS:
        return Path(os.environ.get("APPDATA", HOME / "AppData/Roaming")) / "7DaysToDie"
    if IS_MAC:
        return HOME / "Library/Application Support/7DaysToDie"
    return HOME / ".local/share/7DaysToDie"


def proton_data_dir(library: Path) -> Path:
    return library / "steamapps/compatdata" / CLIENT_APPID / "pfx/drive_c/users/steamuser/AppData/Roaming/7DaysToDie"


SERVER_EXES = ["7DaysToDieServer.exe"] if IS_WINDOWS else ["7DaysToDieServer.x86_64"]
CLIENT_EXES = ["7DaysToDie.exe", "7DaysToDie.x86_64", "7DaysToDie.app"]


def managed_dir(install: Path) -> Path | None:
    for name in ("7DaysToDie_Data", "7DaysToDieServer_Data", "7DaysToDie.app/Contents/Resources/Data"):
        p = install / name / "Managed"
        if (p / "Assembly-CSharp.dll").is_file():
            return p
    return None
