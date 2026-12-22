"""Reading 7 Days to Die logs: group stack traces with their line, drop known noise, find what a mod broke."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

TS = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d) +([\d.]+) (INF|WRN|ERR|EXC|LOG) (.*)$")

# Lines every server or client prints that never mean a mod is broken. Matched against the message.
NOISE = [
    r"IOException in TelnetClient_",                       # each telnet disconnect
    r"Unable to write data to the transport connection",   # same, as an EXC
    r"shader is not supported on this GPU",                 # headless server has no GPU
    r"\[EOS\] \[LogEOSConnect - Error\] DeviceId access credentials already exist",
    r"Failed to fetch Twitch entitlements",
    r"^Next Airdrop",
    r"^\[BACKTRACE\]",
    r"is missing the UnityEngine\.Scripting\.PreserveAttribute",
    r"is missing the UnityEngine\.S",
    r"^save folder does not exist",
    r"\[MultiBlockManager\]\[Alignment\] SetTerrainAlignmentDirty failed",
    r"^Failed to retrieve sign data for global id",
    r"^\[PROPS\] ActionTarget implicitly converted",
    # Expected when an instance runs without Epic Online Services (-crossplatform=None, as load-check does):
    r"^Command line argument 'crossplatform' is not a configfile property",
    r"requires EOS as the cross-platform provider",
    r"^\[Platform\] Platform PSN Errored on init, removing from the list of server platforms",
    r"^\[Discord\] Full Discord integration only available when running with EOS",
    # EOS on a fresh instance: no title-storage cache yet, and a slow HTTP response. Every load-check prints them.
    r"^\[EOS\] \[LogEOSTitleStorage - Warning\] (?:CacheRegistry: could not open registry file|"
    r"Deleting local invalid cache file)",
    r"^\[EOS\] \[LogHttp - Warning\] Payload is incomplete\. Response still processing",
]
_NOISE_RE = re.compile("|".join(f"(?:{n})" for n in NOISE))


@dataclass
class Entry:
    line_no: int
    time: str | None
    uptime: float | None
    level: str          # INF WRN ERR EXC LOG or RAW for lines the engine prints without a timestamp
    message: str
    extra: list[str] = field(default_factory=list)   # stack trace / continuation lines

    @property
    def is_problem(self) -> bool:
        return self.level in ("WRN", "ERR", "EXC")

    @property
    def is_noise(self) -> bool:
        return bool(_NOISE_RE.search(self.message))

    def text(self, max_extra: int = 12) -> str:
        head = f"{self.level} {self.message}"
        if self.extra:
            more = self.extra[:max_extra]
            if len(self.extra) > max_extra:
                more.append(f"... ({len(self.extra) - max_extra} more lines)")
            head += "\n  " + "\n  ".join(s.strip() for s in more)
        return head

    def to_dict(self) -> dict:
        return {"line": self.line_no, "level": self.level, "uptime": self.uptime, "message": self.message,
                "stack": self.extra[:20] if self.extra else None}


def parse(text: str, first_line: int = 1) -> list[Entry]:
    """Split a log into entries. An EXC owns every line after it up to the next blank line: Unity prints the rest of
    the exception message, the `at ...` trace and its own unindented managed trace there, then one empty line."""
    entries: list[Entry] = []
    in_exc = False
    for i, raw in enumerate(text.splitlines(), first_line):
        m = TS.match(raw)
        if m:
            entries.append(Entry(i, m.group(1), float(m.group(2)), m.group(3), m.group(4)))
            in_exc = m.group(3) == "EXC"
        elif not raw.strip():
            in_exc = False
        elif entries and (in_exc or raw.startswith((" ", "\t", "at "))):
            entries[-1].extra.append(raw)
        elif raw.strip():
            level = "ERR" if raw.startswith("ERROR") else "RAW"
            msg = raw
            if raw.startswith("ERROR:") and "shader" in raw.lower():
                msg = raw  # Unity startup shader spam; matched as noise
            entries.append(Entry(i, None, None, level, msg))
    return entries


def read(path: Path, since_byte: int = 0) -> tuple[list[Entry], int]:
    """Parse a log from a byte offset; returns entries and the offset to pass next time."""
    with open(path, "rb") as f:
        f.seek(since_byte)
        data = f.read()
    # Only consume complete lines so a half-written line is read next time.
    cut = data.rfind(b"\n")
    if cut == -1:
        return [], since_byte
    data = data[: cut + 1]
    return parse(data.decode("utf-8", errors="replace")), since_byte + len(data)


def problems(entries: list[Entry], include_noise: bool = False) -> list[Entry]:
    return [e for e in entries if e.is_problem and (include_noise or not e.is_noise)]


def dedupe(entries: list[Entry]) -> list[dict]:
    """Collapse repeats (same message with numbers stripped) and count them."""
    seen: dict[str, dict] = {}
    for e in entries:
        key = e.level + re.sub(r"\d+", "#", e.message)[:200]
        if key in seen:
            seen[key]["count"] += 1
        else:
            d = {"level": e.level, "line": e.line_no, "message": e.message[:600], "count": 1}
            if e.extra:
                d["stack"] = [s.strip() for s in e.extra[:8]]
            seen[key] = d
    return list(seen.values())


# --- mod load analysis --------------------------------------------------------------------------

LOADED_MOD = re.compile(r"^\[MODS\]\s+Loaded Mod: (.+?) \((.*?)\)$")
TRY_FOLDER = re.compile(r"^\[MODS\]\s+Trying to load from folder: '(.+)'$")
XML_DID_NOT_APPLY = re.compile(r'^XML patch for "(.+?)" from mod "(.+?)" did not apply: (.*)$')
XML_FAILED = re.compile(r"^XML loader: (?:Patching|Loading XML patch file) '(.+?)' from mod '(.+?)' failed")
# The game could not load one of its config files (WorldStaticData, XmlPatcher). Its data is then incomplete, so
# whatever else the log says, nothing that depends on that file can be trusted.
DATA_FAILED = re.compile(r"XML loader: (?:(?:Loading and parsing|Executing post load step on|Loading base XML|"
                         r"Compressing XML data for) '(.+?)' failed|XML is missing: (\S+))")


# A stack frame line: `  at Ns.Type.Method (...)`, Unity's `Ns.Type:Method(...)`, maybe after `(wrapper ...)`.
# Group 1 is the method's full name, without its arguments.
FRAME = re.compile(r"^\s*(?:at )?(?:\(wrapper [^)]*\) )?([^\s(]*[.:][^\s(]*) ?\(")
# Unity's own logging frames, which follow every exception: `Log:Exception(...)`, `UnityEngine.Debug:LogError(...)`.
UNITY_LOG_FRAME = re.compile(r"^(?:Log|UnityEngine\.\w+):")


def mod_mentions(names: list[str], folders: list[str] | None = None, assemblies: list[str] | None = None,
                 defined: list[str] | None = None) -> Callable[[Entry], bool]:
    """Build the test for "this log entry is about one of these mods" (#88).

    A name counts only as a whole name, never inside an identifier: `Block` matches `Block "x"`,
    `#@modfolder(Block)` and `Acme.Block::Prefix`, but not `BlocksFromXml.ParseBlock` or `Block-Extras`. In the message and other text
    lines that goes for the mod's name, its assembly names and the names its XML adds (`brickShapes:myShape` too). A
    stack frame counts only when its method's full name has the mod's name or an assembly name as a part
    (`Acme.MyMod.Patch.Prefix`), never on its arguments or on Unity's logging frames, so a mod called `Log` or `Block`
    never claims `Log:Exception(...)` or `BlockShapeNew.Init (Block _block)`. `Mods/<folder>` counts anywhere."""
    def whole(words: list[str], prefix: str = "", end: str = r"(?![\w-])") -> re.Pattern[str] | None:
        words = sorted({w for w in words if w}, key=len, reverse=True)
        return re.compile(rf"(?<![\w-]){prefix}(?:{'|'.join(map(re.escape, words))}){end}") if words else None

    in_text = whole([*names, *(assemblies or []), *(defined or [])])
    in_frame = whole([*names, *(assemblies or [])])
    in_path = whole(folders or [], r"Mods[/\\]", r"(?=[/\\'\")\]]|$)")   # the whole folder name

    def mentions(e: Entry) -> bool:
        for i, line in enumerate((e.message, *e.extra)):
            if in_path and in_path.search(line):
                return True
            frame = FRAME.match(line) if i else None   # the message itself is never a frame
            if frame:
                method = frame.group(1)
                if in_frame and not UNITY_LOG_FRAME.match(method) and in_frame.search(method):
                    return True
            elif in_text and in_text.search(line):
                return True
        return False
    return mentions


def mod_report(entries: list[Entry], mod_names: list[str], folders: list[str] | None = None,
               assemblies: list[str] | None = None, defined: list[str] | None = None) -> dict:
    """What the log says about some mods: loaded or not, XML patches that missed, errors naming them, other problems
    in the log, and config files the game failed to load (`game_data_failed`), whether or not the error names a mod.
    `assemblies` are the mods' DLL names and `defined` the names their XML adds (see `mod_mentions`)."""
    names = set(mod_names)
    mentions = mod_mentions(mod_names, folders, assemblies, defined)
    loaded = {}
    folder_lines: dict[str, list[str]] = {}
    current_folder = None
    for e in entries:
        m = TRY_FOLDER.match(e.message)
        if m:
            current_folder = m.group(1)
            continue
        m = LOADED_MOD.match(e.message)
        if m:
            loaded[m.group(1)] = {"version": m.group(2), "folder": current_folder}
            current_folder = None
            continue
        if current_folder and e.message.startswith("[MODS]") and e.is_problem:
            folder_lines.setdefault(current_folder, []).append(e.text())

    xml_misses, xml_errors, errors, data_failed, other = [], [], [], [], []
    for e in entries:
        m = DATA_FAILED.search(e.message) if e.level in ("ERR", "EXC") else None
        if m:
            file = m.group(1) or m.group(2) + ".xml"   # "XML is missing" names the config without its extension
            data_failed.append({"file": file, "line": e.line_no,
                                "error": [s.strip() for s in e.extra[:3]] or [e.message]})
        m = XML_DID_NOT_APPLY.match(e.message)
        if m and m.group(2) in names:
            xml_misses.append({"file": m.group(1), "mod": m.group(2), "patch": m.group(3)})
            continue
        m = XML_FAILED.match(e.message)
        if m and m.group(2) in names:
            xml_errors.append(e.text(30))
            continue
        if e.is_problem and not e.is_noise:
            if mentions(e):
                errors.append(e.text())
            else:
                other.append(e)

    result = {}
    for n in mod_names:
        result[n] = {"loaded": n in loaded, **(loaded.get(n) or {})}
    for f in folders or []:
        if f in folder_lines:
            result.setdefault("_folder_problems", {})[f] = folder_lines[f]
    return {
        "game_data_failed": data_failed,
        "mods": result,
        "xml_patches_not_applied": xml_misses,
        "xml_errors": xml_errors,
        "errors_mentioning_mod": errors[:50],
        "errors_mentioning_mod_total": len(errors),
        "other_problems_in_log": dedupe(other)[:25],
    }


def latest(folder: Path, pattern: str = "output_log*") -> Path | None:
    logs = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    return logs[0] if logs else None
