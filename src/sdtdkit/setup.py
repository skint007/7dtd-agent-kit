"""First-run setup: report status, write confirmed settings, install the agent skill."""

from __future__ import annotations

import shutil
from pathlib import Path

from . import __version__
from . import config as cfgmod
from . import platform_paths as pp


def status() -> dict:
    cfg = cfgmod.load()
    probs = cfgmod.problems(cfg)
    configured = cfg.source is not None and not any(
        p.startswith(("No config", "client_dir")) for p in probs)
    out = {
        "kit_version": __version__,
        "configured": configured,
        "config_file": str(cfgmod.config_path()),
        "problems": probs,
    }
    if cfg.source:
        out["paths"] = cfg.paths
        out["client"] = cfg.client
        out["tools"] = cfg.tools
        from .detect import version_from_logs
        ver, src = version_from_logs(cfg.paths.get("client_log_dir"))
        if ver:
            out["game_version"] = ver
            known = cfg.client.get("game_version")
            if known and known != ver:
                out["problems"].append(f"The game updated from {known} to {ver} since setup. Decompiled source is "
                                       "re-made automatically; re-run `7dtd-kit mod load-check` on your mods.")
    from . import versions
    upd = versions.check()
    if upd.get("available"):
        out["update"] = upd
    stale = versions.outdated(cfg)
    if stale:
        out["outdated"] = stale
    proj = cfgmod.find_project_file()
    if proj:
        out["project_file"] = str(proj)
    if not configured:
        out["next_step"] = ("Run `7dtd-kit setup detect`, show the user what was found (ask about every item in "
                            "ask_user_about), then save with `7dtd-kit setup write --accept-detected --set key=value ...`.")
    return out


def write(sets: dict, from_detect: bool = False) -> dict:
    cfg = cfgmod.load()
    if from_detect:
        from .detect import detect
        found = detect(deep=True)
        for key, f in found["findings"].items():
            if f.get("value") is None:
                continue
            if key == "client_kind":
                cfg.client["kind"] = f["value"]
            elif key in cfgmod.PATH_KEYS and not cfg.paths.get(key):
                cfg.paths[key] = f["value"]
        if found["game_version"]["value"]:
            cfg.client["game_version"] = found["game_version"]["value"]
        for name, t in found["tools"].items():
            if t.get("path") and not cfg.tools.get(name):
                cfg.tools[name] = t["path"]
        if found["tools"]["ilspycmd"].get("roll_forward"):
            cfg.tools["ilspycmd_roll_forward"] = True
    for key, value in sets.items():
        if key == "client_kind":
            cfg.client["kind"] = value
        elif key.startswith("tools."):
            name = key.split(".", 1)[1]
            cfg.tools[name] = value.lower() == "true" if value.lower() in ("true", "false") else value
        elif key in cfgmod.PATH_KEYS:
            cfg.paths[key] = str(Path(value).expanduser()) if value else ""
        else:
            raise SystemExit(f"Unknown setting {key!r}. Known: {cfgmod.PATH_KEYS + ['client_kind'] + ['tools.' + t for t in cfgmod.TOOL_KEYS]}")
    for key in ("work_dir", "cache_dir"):
        if not cfg.paths.get(key):
            cfg.paths[key] = str(pp.default_work_dir() if key == "work_dir" else pp.default_cache_dir())
    path = cfgmod.save(cfg)
    cfg = cfgmod.load()
    return {"saved": str(path), "paths": cfg.paths, "client": cfg.client, "tools": cfg.tools,
            "problems": cfgmod.problems(cfg)}


def skill_source() -> Path:
    here = Path(__file__).resolve().parent
    for candidate in (here / "_skill" / "7dtd-modding", here.parents[1] / "skill" / "7dtd-modding"):
        if (candidate / "SKILL.md").is_file():
            return candidate
    raise FileNotFoundError("Cannot find the bundled skill folder.")


def skill_roots() -> dict[str, Path]:
    """Where install-skill puts the skill for each agent."""
    import os
    home = Path.home()
    claude = Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser() if os.environ.get("CLAUDE_CONFIG_DIR") else home / ".claude"
    # Codex and opencode read the harness-neutral ~/.agents/skills.
    return {"claude": claude / "skills", "codex": home / ".agents/skills", "opencode": home / ".agents/skills",
            "agents": home / ".agents/skills"}


def install_skill(target: str, dest: str | None = None) -> dict:
    from .versions import STAMP
    if target == "dir":
        if not dest:
            raise SystemExit("--dest is required with target dir")
        root = Path(dest).expanduser()
    else:
        root = skill_roots()[target]
    src = skill_source()
    out = root / src.name
    if out.is_symlink():
        out.unlink()  # someone linked it to a checkout; replace the link, never the checkout
    elif out.exists():
        shutil.rmtree(out)
    root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, out)
    (out / STAMP).write_text(__version__ + "\n")  # lets `7dtd-kit status` spot a copy left behind by an update
    return {"installed": str(out), "version": __version__}
