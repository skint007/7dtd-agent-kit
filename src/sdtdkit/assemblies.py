"""Which game class a mod's C# class comes from, read straight from the mod's DLL: no .NET, no decompiler.

A block's `Class` can name a mod's own class ("AdvancedWorkbench, MyMod"), and only the DLL says what it inherits from.
.NET keeps that in its metadata tables (ECMA-335 II.22)."""

from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

GAME_ASSEMBLY = "Assembly-CSharp"
_MODULE, _TYPEREF, _TYPEDEF, _ASSEMBLY, _ASSEMBLYREF, _NESTEDCLASS = 0, 1, 2, 0x20, 0x23, 0x29

# The columns of each table up to NestedClass, the last one read: a number of bytes, "s" "g" "b" an index into the
# strings, GUIDs or blobs, "t<table>" an index into a table, or the name of a coded index (one into several tables).
_COLUMNS = [c.split() for c in (
    "2 s g g g", "scope s s", "4 s s type t4 t6", "t4", "2 s b", "t6", "4 2 2 s b t8", "t8",                    # 00-07
    "2 2 s", "t2 type", "member s b", "2 constant b", "attribute attributetype b", "marshal b", "2 security b", "2 4 t2",
    "4 t4", "b", "t2 t14", "t14", "2 s type", "t2 t17", "t17", "2 s b",                                         # 10-17
    "2 t6 semantics", "t2 method method", "s", "b", "2 forwarded s t1a", "4 t4", "4 4", "4",
    "4 2 2 2 2 4 b s s", "4", "4 4 4", "2 2 2 2 4 b s s b", "4 t23", "4 4 4 t23", "4 s b", "4 4 s s file",      # 20-27
    "4 4 s file", "t2 t2")]
_CODED = {name: (bits, [int(t, 16) for t in tables.split()]) for name, bits, tables in (
    ("scope", 2, "0 1a 23 1"), ("type", 2, "2 1 1b"), ("member", 3, "2 1 1a 6 1b"), ("constant", 2, "4 8 17"),
    ("attribute", 5, "6 4 1 2 8 9 a 0 e 17 14 11 1a 1b 20 23 26 27 28 2a 2c 2b"), ("attributetype", 3, "6 a"),
    ("marshal", 1, "4 8"), ("security", 2, "2 6 20"), ("semantics", 1, "14 17"), ("method", 1, "6 a"),
    ("forwarded", 1, "4 6"), ("file", 2, "26 23 27"))}


class Assembly(NamedTuple):
    """A .NET DLL: its own name, and each class's full name ("Space.Outer+Nested") -> its parent as (assembly, full
    name), None for a class with no parent or a generic one."""
    name: str
    parents: dict[str, tuple[str, str] | None]


def game_class(value: str, prefix: str, mods=()) -> str | None:
    """The class of the game's that a `Class` property names or that the mod class it names inherits from, such as
    "BlockWorkstation" for "Workstation", or None when it can't be told (no such class in the DLLs of `mods`, the mod
    folders in use, in load order). Names are looked up as ReflectionHelpers.GetTypeWithPrefix does: with `prefix`
    before the class name, then as written; without an assembly after the comma, only among the game's."""
    name, _, assembly = value.partition(",")
    name, assembly = name.strip(), assembly.split(",")[0].strip()
    space, dot, short = name.rpartition(".")
    if _is_game(assembly or GAME_ASSEMBLY):
        return f"{space}{dot}{prefix}{short.removeprefix(prefix)}" if short else None
    loaded: dict[str, Assembly] = {}              # read once, so a rebuild half way changes nothing
    for a in map(read_assembly, _dlls(mods)):
        if a:
            loaded.setdefault(a.name.casefold(), a)              # .NET ignores case, and keeps the first of a name
    own = loaded.get(assembly.casefold())
    at = next(((assembly, n) for n in (f"{space}{dot}{prefix}{short}", name) if own and n in own.parents), None)
    seen = set()
    while at and at not in seen:
        if _is_game(at[0]):
            return at[1]
        seen.add(at)
        home = loaded.get(at[0].casefold())
        at = home.parents.get(at[1]) if home else None
    return None


def _is_game(assembly: str) -> bool:
    return assembly.casefold() == GAME_ASSEMBLY.casefold()


def _dlls(mods) -> list[Path]:
    """The DLLs the game loads for these mods: those right in the mod's folder (Mod.LoadAssemblies)."""
    out = []
    for mod in mods:
        try:
            out += sorted(f for f in Path(mod).iterdir() if f.suffix.lower() == ".dll" and f.is_file())
        except OSError:
            continue
    return out


def read_assembly(dll: Path) -> Assembly | None:
    """What a DLL defines, or None for a file that isn't a .NET DLL or is damaged."""
    try:
        s = dll.stat()
    except OSError:
        return None
    return _read_cached(str(dll), s.st_mtime_ns, s.st_size)


@lru_cache(maxsize=256)
def _read_cached(path: str, _mtime: int, _size: int) -> Assembly | None:
    try:
        return _read(Path(path).read_bytes())
    except (OSError, struct.error, LookupError, ValueError, RecursionError):
        return None


def _metadata(d: bytes) -> dict[bytes, int]:
    """Where each metadata stream of a .NET DLL starts, by name; {} for other files."""
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    if d[:2] != b"MZ" or d[pe:pe + 4] != b"PE\0\0":
        return {}
    count, header_size = struct.unpack_from("<H12xH", d, pe + 6)
    optional = pe + 24
    pe32_plus = d[optional:optional + 2] == b"\x0b\x02"
    sections = [struct.unpack_from("<4I", d, optional + header_size + 40 * i + 8) for i in range(count)]

    def offset(rva):
        for size, start, raw_size, raw in sections:
            if start <= rva < start + max(size, raw_size):
                return rva - start + raw
        raise ValueError(f"no section holds {rva:#x}")

    cli = struct.unpack_from("<I", d, optional + (112 if pe32_plus else 96) + 14 * 8)[0]
    if not cli:
        return {}                                   # a native DLL
    root = offset(struct.unpack_from("<I", d, offset(cli) + 8)[0])
    if d[root:root + 4] != b"BSJB":
        return {}
    at = root + 16 + struct.unpack_from("<I", d, root + 12)[0]                  # past the version string
    streams, count, at = {}, struct.unpack_from("<H", d, at + 2)[0], at + 4
    for _ in range(count):
        name = d[at + 8:d.index(b"\0", at + 8)]
        streams[name] = root + struct.unpack_from("<I", d, at)[0]
        at += 8 + (len(name) // 4 + 1) * 4          # the name ends in a zero and is padded to 4 bytes
    return streams


def _read(d: bytes) -> Assembly | None:
    streams = _metadata(d)
    tables = streams.get(b"#~", streams.get(b"#-"))              # "#-": the same tables, not optimized
    if tables is None or b"#Strings" not in streams:
        return None
    strings, heaps = streams[b"#Strings"], d[tables + 6]
    present = struct.unpack_from("<Q", d, tables + 8)[0]
    rows, at = {}, tables + 24
    for table in range(64):
        if present >> table & 1:
            rows[table] = struct.unpack_from("<I", d, at)[0]
            at += 4
    if heaps & 0x40:
        at += 4                                     # extra data

    def width(column):                              # an index grows from 2 to 4 bytes when what it's into is long
        if column.isdigit():
            return int(column)
        if column in ("s", "g", "b"):
            return 4 if heaps & {"s": 1, "g": 2, "b": 4}[column] else 2
        bits, into = _CODED.get(column) or (0, [int(column[1:], 16)])
        return 4 if max(rows.get(t, 0) for t in into) >= 1 << (16 - bits) else 2

    layout = {}                                     # table -> (where it starts, its row size, its columns' widths)
    for table, columns in enumerate(_COLUMNS):
        widths = [width(c) for c in columns]
        layout[table] = at, sum(widths), widths
        at += rows.get(table, 0) * sum(widths)
    if at > len(d):                                 # a damaged row count, which could mean billions of rows
        raise ValueError("the tables run past the end of the file")

    def cell(table, row, column):                   # rows count from 1, as indexes into tables do
        if not 0 < row <= rows.get(table, 0):
            raise ValueError(f"no row {row} in table {table:#x}")
        start, size, widths = layout[table]
        at = start + (row - 1) * size + sum(widths[:column])
        return int.from_bytes(d[at:at + widths[column]], "little")

    def text(table, row, column):
        s = strings + cell(table, row, column)
        return d[s:d.index(b"\0", s)].decode()

    me = text(_ASSEMBLY, 1, 7)
    outer = {cell(_NESTEDCLASS, r, 0): cell(_NESTEDCLASS, r, 1) for r in range(1, rows.get(_NESTEDCLASS, 0) + 1)}

    def full_name(table, row):                      # both tables hold the name, then the namespace, from column 1
        name, space = text(table, row, 1), text(table, row, 2)
        return f"{space}.{name}" if space else name

    @lru_cache(maxsize=None)
    def defined(row):
        name = full_name(_TYPEDEF, row)
        return f"{defined(outer[row])}+{name}" if row in outer else name

    @lru_cache(maxsize=None)
    def referenced(row):
        scope, name = cell(_TYPEREF, row, 0), full_name(_TYPEREF, row)
        tag, number = scope & 3, scope >> 2
        if tag == 3:                                # nested in another referenced class
            home, outside = referenced(number)
            return home, f"{outside}+{name}"
        return (text(_ASSEMBLYREF, number, 6) if tag == 2 else me), name

    parents = {}
    for row in range(1, rows.get(_TYPEDEF, 0) + 1):
        parent = cell(_TYPEDEF, row, 3)
        tag, number = parent & 3, parent >> 2       # 0 a class defined here, 1 a referenced one, 2 a generic's
        parents[defined(row)] = (None if not number or tag > 1 else
                                 referenced(number) if tag else (me, defined(number)))
    return Assembly(me, parents)
