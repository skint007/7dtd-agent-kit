"""Machine config (~/.config/7dtd-kit/config.toml or %APPDATA%) and the optional per-repo `.7dtd-kit.toml`."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import tomli_w

from . import platform_paths as pp

PATH_KEYS = ["client_dir", "client_data_dir", "client_log_dir", "server_dir", "work_dir", "cache_dir"]
TOOL_KEYS = ["dotnet", "ilspycmd", "ilspycmd_roll_forward", "steamcmd", "blender", "unity", "codex"]
PROJECT_FILE = ".7dtd-kit.toml"


class NotConfigured(Exception):
    """Raised when a command needs a setting that setup has not written yet."""


def config_path() -> Path:
    env = os.environ.get("SDTD_KIT_CONFIG")
    return Path(env) if env else pp.config_dir() / "config.toml"


@dataclass
class Config:
    paths: dict = field(default_factory=dict)
    client: dict = field(default_factory=dict)
    tools: dict = field(default_factory=dict)
    source: Path | None = None

    # --- accessors that fail with a setup hint instead of a KeyError ---------------------------
    def path(self, key: str, must_exist: bool = True) -> Path:
        value = self.paths.get(key)
        if not value:
            raise NotConfigured(f"`{key}` is not set. Run `7dtd-kit setup detect`, confirm with the user, then `7dtd-kit setup write`.")
        p = Path(value).expanduser()
        if must_exist and not p.exists():
            raise NotConfigured(f"`{key}` points at {p}, which does not exist any more. Run setup again.")
        return p

    @property
    def work_dir(self) -> Path:
        p = Path(self.paths.get("work_dir") or pp.default_work_dir()).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cache_dir(self) -> Path:
        p = Path(self.paths.get("cache_dir") or pp.default_cache_dir()).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p

    def tool(self, name: str) -> str | None:
        return self.tools.get(name) or None

    def to_dict(self) -> dict:
        return {"paths": self.paths, "client": self.client, "tools": self.tools}


def load() -> Config:
    p = config_path()
    if not p.is_file():
        return Config()
    with open(p, "rb") as f:
        data = tomllib.load(f)
    return Config(paths=data.get("paths", {}), client=data.get("client", {}), tools=data.get("tools", {}), source=p)


def save(cfg: Config) -> Path:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = {k: {kk: vv for kk, vv in v.items() if vv not in (None, "")} for k, v in cfg.to_dict().items()}
    header = "# Written by `7dtd-kit setup write`. Edit freely; run `7dtd-kit status` to check it.\n"
    p.write_text(header + tomli_w.dumps(clean), encoding="utf-8")
    return p


def problems(cfg: Config) -> list[str]:
    out = []
    if cfg.source is None:
        return ["No config yet. Run `7dtd-kit setup detect`, confirm the findings with the user, then `7dtd-kit setup write`."]
    client = cfg.paths.get("client_dir")
    if not client:
        out.append("client_dir is not set (the game install).")
    elif not pp.managed_dir(Path(client)):
        out.append(f"client_dir {client} does not look like a 7 Days to Die install (no *_Data/Managed/Assembly-CSharp.dll).")
    server = cfg.paths.get("server_dir")
    if not server:
        out.append("server_dir is not set: test servers are unavailable. `7dtd-kit server install --dir <folder>` can add one.")
    elif not any((Path(server) / exe).exists() for exe in pp.SERVER_EXES):
        out.append(f"server_dir {server} has no {pp.SERVER_EXES[0]}.")
    for key in ("client_data_dir", "client_log_dir"):
        v = cfg.paths.get(key)
        if v and not Path(v).exists():
            out.append(f"{key} {v} does not exist (fine until the game has been started once).")
    return out


# --- per-repo project file --------------------------------------------------------------------

def find_project_file(start: Path | None = None) -> Path | None:
    d = (start or Path.cwd()).resolve()
    for p in [d, *d.parents]:
        if (p / PROJECT_FILE).is_file():
            return p / PROJECT_FILE
    return None


def load_project(start: Path | None = None) -> dict:
    p = find_project_file(start)
    if not p:
        return {}
    with open(p, "rb") as f:
        data = tomllib.load(f)
    data["_root"] = str(p.parent)
    return data


def project_mod(mod_path: Path, project: dict | None = None) -> dict:
    """Project-file settings for one mod folder (build command, files to leave out when deploying)."""
    project = project if project is not None else load_project(mod_path)
    root = Path(project.get("_root", "."))
    for entry in project.get("mod", []):
        if (root / entry.get("path", "")).resolve() == mod_path.resolve():
            return entry
    return {}
