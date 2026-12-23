"""Which game class a mod's C# class comes from, read straight from the mod's DLL: no .NET, no decompiler.

A block's `Class` can name a mod's own class ("AdvancedWorkbench, MyMod"), and only the DLL says what it inherits from.
.NET keeps that in two metadata tables (ECMA-335 II.22: TypeRef, TypeDef), which come right after the one-row Module
table, so nothing past them needs reading."""

from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path

GAME_ASSEMBLY = "Assembly-CSharp"
_MODULE, _TYPEREF, _TYPEDEF, _FIELD, _METHOD = 0, 1, 2, 4, 6
_MODULEREF, _TYPESPEC, _ASSEMBLYREF = 0x1A, 0x1B, 0x23
_NESTED = 2                 # the first of TypeAttributes' nested visibilities (0 not public, 1 public)


def game_class(value: str, prefix: str, mods=()) -> str | None:
    """The class of the game's that a `Class` property names or that the mod class it names inherits from, such as
    "BlockWorkstation" for "Workstation", or None when it can't be told (no such class in the DLLs of `mods`, the mod
    folders in use). Names are looked up as ReflectionHelpers.GetTypeWithPrefix does: with `prefix` before the class
    name, then as written; without an assembly after the comma, only among the game's."""
    name, _, assembly = value.partition(",")
    name, assembly = name.strip(), assembly.split(",")[0].strip()
    space, dot, short = name.rpartition(".")
    if assembly in ("", GAME_ASSEMBLY):
        return f"{space}{dot}{prefix}{short.removeprefix(prefix)}" if short else None
    # Type.GetType goes by the assembly's own name, nearly always the file's; the rest are for a renamed DLL
    dlls = sorted(_dlls(mods), key=lambda f: f.stem != assembly)
    for full in (f"{space}{dot}{prefix}{short}", name):
        for dll in dlls:
            if full in type_parents(dll):
                return _ancestor(full, dll, dlls)
    return None


def _ancestor(name: str, dll: Path, dlls: list[Path]) -> str | None:
    """The first class up from `name` that none of `dlls` defines: the game's."""
    seen = set()
    while (dll, name) not in seen:
        seen.add((dll, name))
        parent = type_parents(dll)[name]
        if parent is None:
            return None
        name, own = parent
        if not own:
            home = next((d for d in dlls if name in type_parents(d)), None)     # another mod's class, or the game's
            if home is None:
                return name
            dll = home
        elif name not in type_parents(dll):       # a nested class, which type_parents leaves out
            return None
    return None


def _dlls(mods) -> list[Path]:
    """The DLLs the game loads for these mods: those right in the mod's folder (Mod.LoadAssemblies)."""
    out = []
    for mod in mods:
        try:
            out += sorted(f for f in Path(mod).iterdir() if f.suffix.lower() == ".dll")
        except OSError:
            continue
    return out


def type_parents(dll: Path) -> dict[str, tuple[str, bool] | None]:
    """Full name of each class a .NET DLL defines -> (its parent's full name, whether this DLL defines that too), None
    for a class with no parent or a generic one. Nested classes are left out. {} for a file that isn't a .NET DLL."""
    try:
        s = dll.stat()
    except OSError:
        return {}
    return _type_parents(str(dll), s.st_mtime_ns, s.st_size)


@lru_cache(maxsize=256)
def _type_parents(path: str, _mtime: int, _size: int) -> dict:
    try:
        return _read(Path(path).read_bytes())
    except (OSError, struct.error, IndexError, ValueError):       # not a .NET DLL, or a damaged one
        return {}


def _read(d: bytes) -> dict:
    def u16(at):
        return struct.unpack_from("<H", d, at)[0]

    def u32(at):
        return struct.unpack_from("<I", d, at)[0]

    pe = u32(0x3C)
    if d[:2] != b"MZ" or d[pe:pe + 4] != b"PE\0\0":
        return {}
    optional = pe + 24
    directories = optional + {0x10B: 96, 0x20B: 112}.get(u16(optional), 96)
    first_section = optional + u16(pe + 20)
    sections = [first_section + 40 * i for i in range(u16(pe + 6))]

    def offset(rva):
        for s in sections:
            size, start, raw_size, raw = struct.unpack_from("<4I", d, s + 8)
            if start <= rva < start + max(size, raw_size):
                return rva - start + raw
        raise ValueError(f"no section holds {rva:#x}")

    cli = u32(directories + 14 * 8)
    if not cli:
        return {}                                   # a native DLL
    root = offset(u32(offset(cli) + 8))
    if d[root:root + 4] != b"BSJB":
        return {}
    at = root + 16 + u32(root + 12)                 # past the version string, to the stream count and headers
    streams, count, at = {}, u16(at + 2), at + 4
    for _ in range(count):
        name = d[at + 8:d.index(b"\0", at + 8)]
        streams[name] = root + u32(at)
        at += 8 + (len(name) // 4 + 1) * 4          # the name ends in a zero and is padded to 4 bytes
    if b"#~" not in streams or b"#Strings" not in streams:
        return {}
    tables, strings = streams[b"#~"], streams[b"#Strings"]

    heaps, present = d[tables + 6], struct.unpack_from("<Q", d, tables + 8)[0]
    rows, at = {}, tables + 24
    for table in range(64):
        if present >> table & 1:
            rows[table] = u32(at)
            at += 4

    def width(*of, tag_bits=0):                     # an index into tables grows to 4 bytes when one is long
        return 4 if max(rows.get(t, 0) for t in of) >= 1 << (16 - tag_bits) else 2

    text = 4 if heaps & 1 else 2
    guid = 4 if heaps & 2 else 2
    scope = width(_MODULE, _MODULEREF, _ASSEMBLYREF, _TYPEREF, tag_bits=2)
    parent = width(_TYPEDEF, _TYPEREF, _TYPESPEC, tag_bits=2)

    def index(at, size):
        return u32(at) if size == 4 else u16(at)

    def full_name(at):                              # a name, then its namespace
        name, space = (d[s:d.index(b"\0", s)].decode() for s in
                       (strings + index(at, text), strings + index(at + text, text)))
        return f"{space}.{name}" if space else name

    refs = at + rows.get(_MODULE, 0) * (2 + text + 3 * guid)
    ref_size = scope + 2 * text
    defs = refs + rows.get(_TYPEREF, 0) * ref_size
    def_size = 4 + 2 * text + parent + width(_FIELD) + width(_METHOD)
    out = {}
    for row in range(defs, defs + rows.get(_TYPEDEF, 0) * def_size, def_size):
        if u32(row) & 7 >= _NESTED:
            continue
        coded = index(row + 4 + 2 * text, parent)
        tag, number = coded & 3, (coded >> 2) - 1   # 0 this DLL's TypeDef, 1 a TypeRef, 2 a generic's TypeSpec
        if number < 0 or tag > 1:
            out[full_name(row + 4)] = None
        elif tag:
            out[full_name(row + 4)] = full_name(refs + number * ref_size + scope), False
        else:
            out[full_name(row + 4)] = full_name(defs + number * def_size + 4), True
    return out
