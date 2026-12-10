"""Which kit version is installed, whether a newer one is out, and whether the copies the kit put elsewhere
(the agent skill, the AgentBridge mod in the game) are older than the kit itself.

The newest version is the first `## x.y.z` heading of CHANGELOG.md on the main branch. The check fetches that
one file at most once a day, gives up after a few seconds, and never fails a command: offline it just says it
could not check. Set SDTDKIT_NO_UPDATE_CHECK=1 to turn it off.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__

REPO = "https://github.com/skint007/7dtd-agent-kit"
CHANGELOG_RAW = "https://raw.githubusercontent.com/skint007/7dtd-agent-kit/main/CHANGELOG.md"
CHANGELOG_PAGE = f"{REPO}/blob/main/CHANGELOG.md"
CHECK_EVERY = 24 * 3600
RETRY_AFTER = 3600
TIMEOUT = 4
STAMP = ".kit-version"  # written into each skill copy install-skill makes

_HEADING = re.compile(r"^## (\d+\.\d+\.\d+)(.*)$")


def parse(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def changelog(text: str) -> list[dict]:
    """Entries of a CHANGELOG.md, newest first: version, date (if the heading has one) and note lines."""
    out: list[dict] = []
    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            date = re.search(r"\d{4}-\d{2}-\d{2}", m.group(2))
            out.append({"version": m.group(1), "date": date.group(0) if date else None, "notes": []})
        elif out and line.startswith("## "):
            break  # a heading that is not a version ends the list
        elif out and line.strip():
            if line.startswith("- ") or not out[-1]["notes"]:
                out[-1]["notes"].append(line.strip().removeprefix("- "))
            else:
                out[-1]["notes"][-1] += " " + line.strip()  # wrapped bullet
    return out


def _cache_file() -> Path:
    from . import platform_paths as pp
    return pp.default_cache_dir() / "update-check.json"


def _fetch() -> str:
    url = os.environ.get("SDTDKIT_CHANGELOG_URL", CHANGELOG_RAW)  # forks, and testing an update by hand
    req = urllib.request.Request(url, headers={"User-Agent": f"7dtd-agent-kit/{__version__}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode("utf-8")


def published(force: bool = False) -> tuple[list[dict] | None, str | None]:
    """The changelog on main (cached for a day), or None and the reason it could not be read."""
    if os.environ.get("SDTDKIT_NO_UPDATE_CHECK"):
        return None, "turned off by SDTDKIT_NO_UPDATE_CHECK"
    cache = _cache_file()
    if not force:
        try:
            data = json.loads(cache.read_text())
            # A failed check is retried after an hour, so offline every command doesn't wait on the timeout.
            if time.time() - data["checked"] < (CHECK_EVERY if data["entries"] else RETRY_AFTER):
                return data["entries"], data.get("reason")
        except (OSError, ValueError, KeyError, TypeError):
            pass
    entries, why = None, None
    try:
        entries = changelog(_fetch()) or None
        if not entries:
            why = "the published CHANGELOG.md has no version headings"
    except urllib.error.HTTPError as e:
        why = f"GitHub answered {e.code} for the changelog"
    except Exception as e:  # offline, GitHub down, a proxy: never fail the command over this
        why = f"could not reach GitHub ({type(e).__name__})"
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"checked": time.time(), "entries": entries, "reason": why}))
    except OSError:
        pass
    return entries, why


def install_source() -> dict:
    """How this copy was installed (PEP 610 direct_url.json), which decides how to update it."""
    from importlib import metadata
    here = Path(__file__).resolve().parent
    try:
        dist = metadata.distribution("7dtd-agent-kit")
        raw = dist.read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return {"kind": "source", "path": str(here.parents[1])}
    uv_tool = (Path(sys.prefix) / "uv-receipt.toml").is_file()
    if not raw:
        return {"kind": "index", "uv_tool": uv_tool}
    d = json.loads(raw)
    url = d.get("url", "")
    if d.get("dir_info", {}).get("editable"):
        path = urllib.request.url2pathname(url.removeprefix("file://")) if url.startswith("file://") else url
        return {"kind": "checkout", "path": path, "uv_tool": uv_tool}
    if "vcs_info" in d:
        return {"kind": "git", "url": url, "rev": d["vcs_info"].get("requested_revision"), "uv_tool": uv_tool}
    return {"kind": "archive", "url": url, "uv_tool": uv_tool}


def update_command(src: dict | None = None) -> str:
    src = src or install_source()
    main_git = f"git+{REPO}"
    if src["kind"] in ("checkout", "source"):
        return f"git -C \"{src['path']}\" pull"
    if src.get("uv_tool"):
        if src["kind"] == "git" and src.get("rev"):  # pinned to a tag or commit: upgrade would stay there
            return f"uv tool install --reinstall {main_git}"
        return "uv tool upgrade 7dtd-agent-kit"
    url = src.get("url") or f"{REPO}/archive/refs/heads/main.zip"
    if src["kind"] == "git":
        url = f"git+{url}"
    return f"\"{sys.executable}\" -m pip install --user --upgrade --force-reinstall {url}"


def check(force: bool = False) -> dict:
    """Installed version against the newest published one, with what changed in between."""
    out: dict = {"installed": __version__}
    entries, why = published(force)
    if entries is None:
        out.update(checked=False, reason=why)
        return out
    latest = entries[0]["version"]
    out.update(checked=True, latest=latest, available=parse(latest) > parse(__version__))
    if out["available"]:
        newer = [e for e in entries if parse(e["version"]) > parse(__version__)]
        out["whats_new"] = newer[:5]
        src = install_source()
        then = ("" if src["kind"] in ("checkout", "source") else
                "; then `7dtd-kit install-skill <claude|codex|...>` to refresh the skill")
        out["how_to_update"] = (f"{update_command(src)}{then}, and start a new agent session so the MCP server "
                                "and skill reload.")
        out["changelog"] = CHANGELOG_PAGE
    return out


# --- copies the kit installed elsewhere ----------------------------------------------------------

def skill_copies() -> list[dict]:
    """Every installed copy of the skill in the places install-skill writes to."""
    from .setup import skill_roots
    seen, out = set(), []
    for target, root in skill_roots().items():
        d = root / "7dtd-modding"
        if d in seen or not (d / "SKILL.md").is_file():
            continue
        seen.add(d)
        if d.is_symlink():  # linked to a checkout: it is whatever the checkout holds
            out.append({"target": target, "path": str(d), "version": None, "linked": str(d.resolve())})
            continue
        stamp = d / STAMP
        version = stamp.read_text().strip() if stamp.is_file() else None
        out.append({"target": target, "path": str(d), "version": version})
    return out


def _modinfo_version(folder: Path) -> str | None:
    try:
        m = re.search(r'<Version\s+value="([^"]+)"', (folder / "ModInfo.xml").read_text(encoding="utf-8-sig"))
    except OSError:
        return None
    return m.group(1) if m else None


def bridge_in_client(cfg) -> dict | None:
    """The AgentBridge copy in the game client's Mods folder, if there is one, against the bundled one."""
    from . import bridge, mods
    try:
        installed = mods.client_mods_dir(cfg) / "AgentBridge"
        bundled = _modinfo_version(bridge.bundled_mod())
    except Exception:
        return None
    if not installed.is_dir():
        return None
    return {"path": str(installed), "version": _modinfo_version(installed), "bundled": bundled}


def outdated(cfg=None) -> list[str]:
    """Plain-language notes for each installed copy that is older than this kit."""
    notes = []
    for c in skill_copies():
        if c.get("linked") or c["version"] == __version__:
            continue
        was = f"kit {c['version']}" if c["version"] else "a kit older than 0.2.0"
        notes.append(f"The skill at {c['path']} is from {was}; this is kit {__version__}. Refresh it with "
                     f"`7dtd-kit install-skill {c['target']}`, then start a new agent session.")
    if cfg is not None and cfg.source:
        b = bridge_in_client(cfg)
        if b and b["bundled"] and b["version"] and parse(b["version"]) < parse(b["bundled"]):
            notes.append(f"The AgentBridge mod in the game ({b['path']}) is {b['version']}; this kit ships "
                         f"{b['bundled']}. Update it with `7dtd-kit bridge install --to client`, then restart the game.")
    return notes


def report(cfg=None, force: bool = False) -> dict:
    out = {"kit_version": __version__, "installed_from": install_source(), "update": check(force),
           "skill_copies": skill_copies()}
    if cfg is not None and cfg.source:
        b = bridge_in_client(cfg)
        if b:
            out["bridge_in_client"] = b
    out["outdated"] = outdated(cfg)
    return out
