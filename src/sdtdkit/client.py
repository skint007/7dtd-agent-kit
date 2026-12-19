"""The player's game client: is it running, and what does its newest log say."""

from __future__ import annotations

import re
from pathlib import Path

from . import logs, mods
from .config import Config, NotConfigured


def _log_dir(cfg: Config) -> Path:
    return cfg.path("client_log_dir")


def latest_log(cfg: Config) -> Path:
    d = _log_dir(cfg)
    p = logs.latest(d, "output_log*") or (d / "Player.log" if (d / "Player.log").exists() else None)
    if not p:
        raise NotConfigured(f"No client logs in {d} yet. Start the game once.")
    return p


def status(cfg: Config) -> dict:
    running = mods.client_running()
    out: dict = {"running": bool(running), "processes": running}
    try:
        log = latest_log(cfg)
        entries, _ = logs.read(log)
        out["log"] = str(log)
        out["mods_loaded"] = [f"{m.group(1)} {m.group(2)}" for e in entries if (m := logs.LOADED_MOD.match(e.message))]
        ver = next((e.message for e in entries[:300] if e.message.startswith("Version: ")), None)
        out["version"] = ver
        out["problem_count"] = len(logs.problems(entries))
    except NotConfigured as e:
        out["log"] = None
        out["note"] = str(e)
    mods_dir = cfg.path("client_dir") / "Mods"
    out["mods_folder"] = str(mods_dir)
    out["mods_installed"] = sorted(p.name for p in mods_dir.iterdir() if (p / "ModInfo.xml").is_file()) if mods_dir.is_dir() else []
    return out


def log(cfg: Config, tail: int = 80, problems_only: bool = False, grep: str | None = None,
        include_noise: bool = False) -> dict:
    path = latest_log(cfg)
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
