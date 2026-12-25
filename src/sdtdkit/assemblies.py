"""Which game class a mod's C# class comes from, read straight from the mod's DLL: no .NET, no decompiler.

A block's `Class` can name a mod's own class ("AdvancedWorkbench, MyMod"), and only the DLL says what it inherits from.
.NET keeps that in its metadata tables (ECMA-335 II.22)."""

from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

GAME_ASSEMBLY = "Assembly-CSharp"
_MODULE, _TYPEREF, _TYPEDEF, _TYPESPEC = 0, 1, 2, 0x1B
_ASSEMBLY, _ASSEMBLYREF, _EXPORTEDTYPE, _NESTEDCLASS = 0x20, 0x23, 0x27, 0x29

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
    """A .NET DLL: its own name, each class's full name ("Space.Outer+Nested", "Space.Generic`1") -> its parent as
    (assembly, full name) or None, and the classes that moved to another DLL, with those nested in them -> that DLL's
    name."""
    name: str
    parents: dict[str, tuple[str, str] | None]
    moved: dict[str, str]


def game_class(value: str, prefix: str, mods=()) -> str | None:
    """The class of the game's that a `Class` property names or that the mod class it names inherits from, such as
    "BlockWorkstation" for "Workstation", or None when it can't be told (no such class in the DLLs of `mods`, the mod
    folders in use, in load order). Names are looked up as ReflectionHelpers.GetTypeWithPrefix does: with `prefix`
    before the class name, then as written; without an assembly after the comma, only among the game's."""
    name, assembly = _split(value)
    generic = name.find("`")
    space, dot, short = name[:generic if generic >= 0 else None].rpartition(".")
    short += name[len(space + dot + short):]
    if _is_game(assembly or GAME_ASSEMBLY):
        return f"{space}{dot}{prefix}{short.removeprefix(prefix)}" if short else None
    loaded: dict[str, Assembly] = {}              # read once, so a rebuild half way changes nothing
    for a in map(read_assembly, _dlls(mods)):
        if a:
            loaded.setdefault(a.name.casefold(), a)              # .NET ignores case, and keeps the first of a name

    def find(home, name):                         # where the class really is: a DLL can say that it moved to another
        for _ in range(len(loaded) + 1):          # two can point at each other
            a = loaded.get(home.casefold())
            if _is_game(home) or a and name in a.parents:
                return home, name
            home = a.moved.get(name.partition("+")[0]) if a else None
            if not home:
                return None
        return None

    at = find(assembly, f"{space}{dot}{prefix}{short}") or find(assembly, name)
    seen = set()
    while at and at not in seen:
        if _is_game(at[0]):
            return at[1]
        seen.add(at)
        parent = loaded[at[0].casefold()].parents[at[1]]
        at = parent and find(*parent)
    return None


def _split(value: str) -> tuple[str, str]:
    """The class and the assembly in a type name, without type arguments: "Bench`1[[System.Int32, mscorlib]], MyMod"
    is ("Bench`1", "MyMod"), as a DLL has one class for them all."""
    generic, depth, end, closed = value.find("`"), 0, len(value), 0
    for i, c in enumerate(value):
        depth += (c == "[") - (c == "]")
        if c == "," and depth == 0:
            end = i
            break
        if c == "]" and depth == 0 and not closed:
            closed = i + 1
    name, assembly = value[:end], value[end + 1:].split(",")[0]
    if 0 <= generic < end and closed:             # what follows the arguments stays: "Bench`1[...][]" is an array
        name = name.partition("[")[0] + name[closed:]
    return name.strip(), assembly.strip()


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
        return _read(dll.read_bytes())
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

    def full_name(table, row, column=1):            # tables hold the name, then the namespace
        name, space = text(table, row, column), text(table, row, column + 1)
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

    def class_at(index):                            # a "type" coded index
        tag, number = index & 3, index >> 2         # 0 a class defined here, 1 a referenced one, 2 a generic's
        if not number:
            return None
        if tag == 3:
            raise ValueError("no such kind of class")
        if tag == 2:
            return generic(streams[b"#Blob"] + cell(_TYPESPEC, number, 0))
        return referenced(number) if tag else (me, defined(number))

    def generic(at):                                # the class in the signature of "Bench<int>" (II.23.2.14)
        size, at = _compressed(d, at)
        signature = d[at:at + size]
        if signature[0] != 0x15 or signature[1] != 0x12:         # GENERICINST CLASS
            return None
        index, _ = _compressed(signature, 2)
        return class_at(index) if index & 3 < 2 else None

    parents = {defined(row): class_at(cell(_TYPEDEF, row, 3)) for row in range(1, rows.get(_TYPEDEF, 0) + 1)}
    moved = {}
    for row in range(1, rows.get(_EXPORTEDTYPE, 0) + 1):         # nested classes have rows too, but go by the outer one
        into = cell(_EXPORTEDTYPE, row, 4)
        if into & 3 == 1 and cell(_EXPORTEDTYPE, row, 0) & 0x200000:            # IsTypeForwarder, to another assembly
            moved[full_name(_EXPORTEDTYPE, row, 2)] = text(_ASSEMBLYREF, into >> 2, 6)
    return Assembly(me, parents, moved)


def _compressed(d: bytes, at: int) -> tuple[int, int]:
    """A number as signatures hold it, in 1, 2 or 4 bytes (II.23.2), and where it ends."""
    size = 1 if d[at] < 0x80 else 2 if d[at] < 0xC0 else 4
    return int.from_bytes(d[at:at + size], "big") & (0x7F, 0x3FFF, 0, 0x1FFFFFFF)[size - 1], at + size
