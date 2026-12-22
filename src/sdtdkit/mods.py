"""Mod folders: read ModInfo.xml, deploy a copy somewhere the game loads it, and check it loads cleanly."""

from __future__ import annotations

import codecs
import fnmatch
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path
from xml.etree import ElementTree as ET

from .config import Config, NotConfigured, project_mod

DEFAULT_EXCLUDE = [".git", ".github", ".vs", ".vscode", ".idea", "bin", "obj", "*.csproj", "*.sln", "*.user",
                   "__pycache__", "*.pdb", ".DS_Store", "Thumbs.db", ".7dtd-kit-deployed"]
MARKER = ".7dtd-kit-deployed"


class ModError(Exception):
    pass


# Mod.nameValidationRegex. .NET's `$` also matches before a final newline, and so does Python's with re.match.
NAME_PATTERN = re.compile(r"^[0-9a-zA-Z_\-]+$")
MOD_INFO_KEYS = ("Name", "DisplayName", "Version", "Author", "Description", "Website")
# The byte order marks StreamReader.DetectEncoding switches on, longest first. Without one it reads UTF-8.
BOMS = ((b"\xff\xfe\x00\x00", "utf-32-le"), (b"\x00\x00\xfe\xff", "utf-32-be"), (b"\xef\xbb\xbf", "utf-8"),
        (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"))
XML_VERSION = re.compile(r"<\?xml\s+version\s*=\s*(['\"])(.*?)\1")


def _xml_text(data: bytes) -> str:
    """A ModInfo.xml's text as the game reads it (XmlFile.load): a StreamReader over UTF-8 that switches on a byte
    order mark. An encoding declaration changes nothing, bytes that aren't valid become U+FFFD, and Mono's reader
    drops a sequence cut off at the end of the file, as it never flushes its decoder."""
    bom, codec = next(((b, c) for b, c in BOMS if data.startswith(b)), (b"", "utf-8"))
    return codecs.getincrementaldecoder(codec)(errors="replace").decode(data[len(bom):])


def read_mod_info(folder: Path) -> dict[str, str | None]:
    """A mod folder's ModInfo.xml values (each of MOD_INFO_KEYS, None when absent), as the game's loader reads them.
    Raises ModError, with the reason the game logs, for every ModInfo.xml the loader refuses
    (Mod.LoadDefinitionFromFolder and parseModInfoV2, V 3.5.0 b16). A missing or bad Version only gets a warning
    in game, so it passes. mod_info and gamedata.mod_config both go through here, so a mod the game skips is an
    error in xml-check and load-check and doesn't count as loaded when the kit applies mods' patches."""
    f = folder / "ModInfo.xml"
    if not f.is_file():
        raise ModError(f"{folder} has no ModInfo.xml, so the game will not load it as a mod.")
    try:
        text = _xml_text(f.read_bytes())
        if text.startswith("\ufeff"):          # ElementTree skips a second byte order mark, .NET's reader doesn't
            raise ET.ParseError("a second byte order mark before the root, which the game reads as text")
        if "\x00" in text:      # XML forbids it; expat would take it for UTF-16 and read the file again as that
            raise ET.ParseError("a NUL character, so the file may be UTF-16 without a byte order mark")
        if (decl := XML_VERSION.match(text)) and decl[2] != "1.0":     # .NET's XML reader takes 1.0 only
            raise ET.ParseError(f"XML version {decl[2]!r}, the game reads only 1.0")
        root = ET.fromstring(text)
    except (OSError, ET.ParseError) as e:
        raise ModError(f"{f} is not valid XML ({e}), so the game will not load this mod.") from e

    def refused(reason: str, fix: str) -> ModError:
        return ModError(f"{f}: the game logs \"{folder.name}/ModInfo.xml {reason}\" and loads none of this mod. {fix}")

    if root.find("ModInfo") is not None:
        raise refused("in legacy format. V2 required to load mod",
                      "This is the legacy <ModInfo> layout; write V2: <xml><Name value=.../><DisplayName value=.../></xml>.")
    info: dict[str, str | None] = {}
    for key in MOD_INFO_KEYS:            # Mod.getElementAttributeValue: exactly one such element, with a value
        els = root.findall(key)
        info[key] = els[0].get("value") if len(els) == 1 else None
    names = root.findall("Name")
    if len(names) != 1:
        raise refused("does not have exactly one 'Name' element, ignoring", 'Give it one <Name value="..."/>.')
    if info["Name"] is None:
        raise refused("'Name' element does not have a 'value' attribute, ignoring", 'Write it as <Name value="..."/>.')
    if not info["Name"]:
        raise refused("does not specify a non-empty Name, ignoring", 'Give <Name value="..."/> a value.')
    if not NAME_PATTERN.match(info["Name"]):
        raise refused(f"does not define a valid non-empty Name ({NAME_PATTERN.pattern}), ignoring",
                      f"Name {info['Name']!r} may only hold letters, digits, '_' and '-'; put the rest in DisplayName.")
    if not info["DisplayName"]:
        raise refused("does not define a non-empty DisplayName, ignoring", 'Add <DisplayName value="..."/>.')
    if info["Version"] == "":
        info["Version"] = None           # the game keeps an empty Version as none
    return info


def mod_info(path: Path) -> dict:
    """read_mod_info plus where the mod is and the assemblies it ships."""
    info: dict = read_mod_info(path)
    info["folder"] = path.name
    info["path"] = str(path.resolve())
    info["assemblies"] = sorted(p.stem for p in path.glob("*.dll"))
    return info


def _excluded(rel: str, patterns: list[str]) -> bool:
    parts = rel.split("/")
    return any(fnmatch.fnmatch(part, pat) for part in parts for pat in patterns) or any(fnmatch.fnmatch(rel, p) for p in patterns)


def _files(src: Path, patterns: list[str]) -> list[Path]:
    out = []
    for p in sorted(src.rglob("*")):
        if p.is_file() and not _excluded(p.relative_to(src).as_posix(), patterns):
            out.append(p)
    return out


def _manifest(root: Path, files: list[Path]) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()[:16] for p in files}


def deploy(cfg: Config, src: Path, mods_dir: Path, force: bool = False) -> dict:
    """Copy a mod folder into a Mods folder, leaving out source and build files.

    A marker file records what we copied. We refuse to overwrite a folder we did not deploy, or one
    changed since we deployed it, unless `force`: that copy may hold someone's own edits. The new copy is
    built next to the old one and swapped in, so a failure (e.g. a DLL locked by a running game on Windows)
    leaves the old copy intact.
    """
    src = src.resolve()
    info = mod_info(src)
    settings = project_mod(src)
    patterns = DEFAULT_EXCLUDE + list(settings.get("exclude", []))
    dest = (mods_dir / src.name).resolve()
    if dest == src or dest.is_relative_to(src) or src.is_relative_to(dest):
        raise ModError(f"{src} already is the copy in {mods_dir}: the game loads it from there as it is. "
                       "Nothing to deploy (deploying would replace the source with itself).")
    if dest.exists() and not force:
        marker = dest / MARKER
        if not marker.is_file():
            raise ModError(f"{dest} exists and was not put there by 7dtd-kit, so it may hold edits of its own. "
                           "Show the user what is there and ask before replacing it (force).")
        recorded = json.loads(marker.read_text()).get("files", {})
        current = _manifest(dest, [p for p in dest.rglob("*") if p.is_file() and p.name != MARKER])
        if recorded != current:
            changed = sorted(set(recorded.items()) ^ set(current.items()))
            raise ModError(f"{dest} changed since 7dtd-kit deployed it ({len(changed)} differing entries, e.g. "
                           f"{changed[0][0]}). Show the user and ask before replacing it (force).")
    files = _files(src, patterns)
    staging = dest.with_name(dest.name + ".7dtd-kit-new")
    old = dest.with_name(dest.name + ".7dtd-kit-old")
    for leftover in (staging, old):
        if leftover.exists():
            shutil.rmtree(leftover)
    for p in files:
        target = staging / p.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
    manifest = _manifest(staging, [staging / p.relative_to(src) for p in files])
    (staging / MARKER).write_text(json.dumps({"from": str(src), "at": time.time(), "files": manifest}, indent=1))
    try:
        if dest.exists():
            dest.rename(old)
        staging.rename(dest)
    except OSError as e:
        if old.exists() and not dest.exists():
            old.rename(dest)
        shutil.rmtree(staging, ignore_errors=True)
        raise ModError(f"Could not replace {dest} ({e}). Is the game running and holding its files? Close it and retry.") from e
    shutil.rmtree(old, ignore_errors=True)
    return {"mod": info["Name"], "version": info.get("Version"), "to": str(dest), "files": len(files)}


def client_mods_dir(cfg: Config) -> Path:
    return cfg.path("client_dir") / "Mods"


def client_running() -> list[dict]:
    import psutil

    out = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        name = (p.info.get("name") or "").lower()
        cmd = " ".join(p.info.get("cmdline") or [])
        if name.startswith("7daystodie") and "server" not in name or ("7DaysToDie.exe" in cmd and "Server" not in cmd):
            out.append({"pid": p.info["pid"], "name": p.info.get("name")})
    return out


def deploy_to_client(cfg: Config, src: Path, force: bool = False) -> dict:
    d = client_mods_dir(cfg)
    d.mkdir(exist_ok=True)
    result = deploy(cfg, src, d, force)
    if client_running():
        result["note"] = "The game is running: it only loads mods at startup, so it must be restarted to see this."
    return result


def defined_names(mod_dir: Path) -> set[str]:
    """`name` attributes of elements a mod adds through its XML patches (new items, blocks, buffs...)."""
    from lxml import etree

    names: set[str] = set()
    config = mod_dir / "Config"
    if not config.is_dir():
        return names
    for f in config.rglob("*.xml"):
        try:
            root = etree.parse(str(f)).getroot()
        except etree.XMLSyntaxError:
            continue
        for op in root.iter("append", "prepend", "insertAfter", "insertBefore", "set"):
            for el in op.iter():
                if el is not op and isinstance(el.tag, str) and el.tag != "property" and el.get("name"):
                    names.add(el.get("name"))
    return {n for n in names if len(n) >= 4}


def load_check(cfg: Config, mod_paths: list[Path], instance: str | None = None, world: str = "Navezgane",
               timeout: float = 900, keep_running: bool = False) -> dict:
    """Boot a throwaway server with exactly these mods and report whether each loaded cleanly."""
    from . import logs, server

    infos = [mod_info(p.resolve()) for p in mod_paths]
    # A fresh instance per run, so parallel agents never share (or wipe) one.
    throwaway = instance is None
    instance = instance or f"loadcheck-{os.getpid()}-{int(time.time()) % 100000}"
    inst = server.Instance(cfg, instance)
    if not inst.exists():
        # Loading a mod needs nothing from Epic, whose login can fail and take the server down (#133). A server that
        # outlives the check keeps the login: a player may join it.
        server.create(cfg, instance, world=world, bridge=False,
                      eos=False if throwaway and not keep_running else None)
    elif inst.process():
        raise ModError(f"Instance {instance!r} is running; stop it first or omit the instance name.")
    for child in inst.mods_dir.iterdir() if inst.mods_dir.exists() else []:
        if child.is_dir():
            shutil.rmtree(child)
    try:
        started = server.start(cfg, instance, [str(p) for p in mod_paths], fresh=True, timeout=timeout)
    except Exception:
        if throwaway and not inst.process():
            server.delete(cfg, instance)
        raise
    entries, _ = logs.read(inst.log_file)
    # Errors from the mod's content often name what it defines (an item, a buff), not the mod itself.
    defined = sorted({n for p in mod_paths for n in defined_names(p.resolve())})
    report = logs.mod_report(entries, [i["Name"] for i in infos], [i["folder"] for i in infos],
                             assemblies=[a for i in infos for a in i["assemblies"]], defined=defined)
    # A config file that failed to load fails the check even when no line names the mod: the game ran on partial data.
    ok = (started.get("ready") and all(m.get("loaded") for k, m in report["mods"].items() if not k.startswith("_"))
          and not report["game_data_failed"] and not report["xml_patches_not_applied"] and not report["xml_errors"]
          and not report["errors_mentioning_mod"])
    if not keep_running:
        server.stop(cfg, instance)
        log_copy = cfg.work_dir / "logs" / f"{instance}.log"
        log_copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(inst.log_file, log_copy)
    # The offline check reads the copies the server loaded, so it orders them as the server does: one Mods folder,
    # by folder name alone (gamedata.load_order), not the client's Mods folders first.
    from . import xmlcheck
    copies = [Path(d["to"]) for d in started.get("deployed", []) if "to" in d]
    offline = {}
    try:
        for p in copies:
            x = xmlcheck.check_mod(cfg, p, deps=[q for q in copies if q != p])
            offline[x.get("name", p.name)] = {"ok": x["ok"], "errors": x["errors"], "warnings": x["warnings"]}
    finally:
        if throwaway and not keep_running:
            server.delete(cfg, instance)
    return {
        "ok": bool(ok) and all(v["ok"] for v in offline.values()),
        "offline_xml_check": offline,
        "server_ready": started.get("ready"),
        "startup_seconds": started.get("seconds"),
        **({"hint": started["hint"]} if "hint" in started else {}),
        **report,
        "shared_mods_also_loaded": server.shared_mods(cfg),
        "log": str(log_copy) if not keep_running else str(inst.log_file),
        **({"instance": instance} if keep_running else {}),
        "note": "This proves the mod loads and its XML applies on a server. Client-only code (UI, input, rendering) "
                "is not exercised; Harmony patches on client-only methods may still fail in the game client.",
    }
