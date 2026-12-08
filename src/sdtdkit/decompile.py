"""Decompiled game source, cached per build of the assembly (so a game update re-decompiles by itself)."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import platform_paths as pp
from .config import Config, NotConfigured


class DecompileError(Exception):
    pass


def managed_dir(cfg: Config) -> Path:
    for key in ("client_dir", "server_dir"):
        v = cfg.paths.get(key)
        if v:
            m = pp.managed_dir(Path(v))
            if m:
                return m
    raise NotConfigured("No game install with a Managed folder is configured. Run setup.")


def assembly_path(cfg: Config, assembly: str) -> Path:
    p = Path(assembly)
    if p.suffix == ".dll" and p.is_file():
        return p
    m = managed_dir(cfg) / f"{assembly}.dll"
    if not m.is_file():
        raise DecompileError(f"No {assembly}.dll in {managed_dir(cfg)}. Pass a path to a .dll for mod assemblies.")
    return m


def _hash(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def cache_path(cfg: Config, assembly: str = "Assembly-CSharp") -> dict:
    dll = assembly_path(cfg, assembly)
    root = cfg.cache_dir / "decompile" / _hash(dll)
    project = root / dll.stem
    return {"assembly": str(dll), "dir": str(project), "complete": (root / f"{dll.stem}.done").exists()}


def _ilspy(cfg: Config) -> tuple[str, dict]:
    exe = cfg.tool("ilspycmd") or shutil.which("ilspycmd")
    if not exe:
        raise DecompileError("ilspycmd is not installed. Install it with `dotnet tool install -g ilspycmd` (needs a .NET SDK).")
    env = dict(os.environ)
    if cfg.tools.get("ilspycmd_roll_forward"):
        env["DOTNET_ROLL_FORWARD"] = "Major"
    return exe, env


def decompile_all(cfg: Config, assembly: str = "Assembly-CSharp") -> dict:
    info = cache_path(cfg, assembly)
    if info["complete"]:
        return {**info, "note": "Already decompiled for this build."}
    exe, env = _ilspy(cfg)
    project = Path(info["dir"])
    if project.exists():
        shutil.rmtree(project)
    project.mkdir(parents=True)
    dll = Path(info["assembly"])
    p = subprocess.run([exe, "-p", "-o", str(project), "-r", str(dll.parent), str(dll)], capture_output=True,
                       encoding="utf-8", errors="replace", env=env, cwd=str(project.parent))
    if p.returncode != 0:
        raise DecompileError(f"ilspycmd failed: {(p.stderr or p.stdout)[-2000:]}")
    (project.parent / f"{dll.stem}.done").write_text("ok")
    files = sum(1 for _ in project.rglob("*.cs"))
    return {**cache_path(cfg, assembly), "files": files}


def _single_type(cfg: Config, dll: Path, type_name: str) -> str:
    """Decompile one type with `ilspycmd -t` (a few seconds), cached."""
    cache = cfg.cache_dir / "decompile" / _hash(dll) / "types"
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{type_name}.cs"
    if f.is_file():
        return f.read_text(encoding="utf-8")
    exe, env = _ilspy(cfg)
    p = subprocess.run([exe, "-t", type_name, "-r", str(dll.parent), str(dll)], capture_output=True, encoding="utf-8", errors="replace",
                       env=env, cwd=str(cache))
    if p.returncode != 0 or not p.stdout.strip():
        raise DecompileError(f"ilspycmd could not decompile {type_name}: {(p.stderr or p.stdout)[-800:]}")
    f.write_text(p.stdout, encoding="utf-8")
    return p.stdout


def _find_type_file(project: Path, name: str) -> Path | None:
    simple = name.split(".")[-1]
    hits = list(project.rglob(f"{simple}.cs"))
    if len(hits) == 1:
        return hits[0]
    for h in hits:
        if h.relative_to(project).with_suffix("").as_posix().replace("/", ".") == name:
            return h
    return hits[0] if hits else None


def _extract_nested(src: str, inner: str) -> str | None:
    m = re.search(r"^(\s*)(?:\[[^\n]*\]\s*\n\s*)*(?:public|private|internal|protected)[^\n]*\b(?:class|struct|enum|interface)\s+" + re.escape(inner) + r"\b[^\n]*\n", src, re.M)
    if not m:
        return None
    return _block_from(src, m.start())


def _block_from(src: str, start: int) -> str:
    depth, i, began = 0, src.index("{", start) if "{" in src[start:] else len(src), False
    j = i
    while j < len(src):
        c = src[j]
        if c == "{":
            depth += 1
            began = True
        elif c == "}":
            depth -= 1
            if began and depth == 0:
                return src[start: j + 1]
        j += 1
    return src[start:]


def _members(src: str, pattern: str) -> str:
    """Members (methods, properties, fields, nested types) whose declaration line matches `pattern`."""
    rx = re.compile(pattern)
    lines = src.splitlines(keepends=True)
    # Member indent = indent of the first non-brace line after the type's opening brace.
    open_idx = next((i for i, l in enumerate(lines) if l.strip() == "{"), None)
    if open_idx is None:
        return src
    indent = None
    for l in lines[open_idx + 1:]:
        if l.strip() and l.strip() not in ("{", "}"):
            indent = l[: len(l) - len(l.lstrip())]
            break
    out, i = [], open_idx + 1
    while i < len(lines):
        l = lines[i]
        if l.startswith(indent) and not l.startswith(indent + "\t") and not l.startswith(indent + " ") and l.strip() not in ("{", "}"):
            start = i
            while lines[i].strip().startswith("[") and i + 1 < len(lines):
                i += 1
            decl = lines[i]
            j = i + 1
            if j < len(lines) and lines[j].strip() == "{":
                depth = 0
                while j < len(lines):
                    depth += lines[j].count("{") - lines[j].count("}")
                    j += 1
                    if depth <= 0:
                        break
            if rx.search(decl):
                out.append("".join(lines[start:j]))
            i = j
            continue
        i += 1
    return "\n".join(out) if out else f"// no member declaration matches /{pattern}/"


def type_source(cfg: Config, type_name: str, assembly: str = "Assembly-CSharp", member: str | None = None,
                max_chars: int = 60000) -> dict:
    dll = assembly_path(cfg, assembly)
    outer, _, inner = type_name.replace("+", "/").partition("/")
    if not inner and "." in type_name and type_name.split(".")[0][:1].isupper():
        # "Outer.Inner" may be a nested type or a namespace; try the full name first.
        pass
    info = cache_path(cfg, assembly)
    src = None
    if info["complete"]:
        f = _find_type_file(Path(info["dir"]), outer)
        if f:
            src = f.read_text(encoding="utf-8", errors="replace")
    if src is None:
        try:
            src = _single_type(cfg, dll, outer)
        except DecompileError:
            if "." in outer:
                parent, child = outer.rsplit(".", 1)
                src = _single_type(cfg, dll, parent)
                inner = child
            else:
                raise
    if inner:
        nested = _extract_nested(src, inner.split("/")[-1])
        if nested is None:
            raise DecompileError(f"No nested type {inner} inside {outer}.")
        src = nested
    if member:
        src = _members(src, member)
    truncated = len(src) > max_chars
    return {"type": type_name, "assembly": str(dll), "source": src[:max_chars], "truncated": truncated,
            **({"hint": "Narrow with member=<regex> to get only some members."} if truncated else {})}


def search(cfg: Config, pattern: str, assembly: str = "Assembly-CSharp", limit: int = 60) -> dict:
    info = cache_path(cfg, assembly)
    if not info["complete"]:
        decompile_all(cfg, assembly)
        info = cache_path(cfg, assembly)
    project = Path(info["dir"])
    rg = shutil.which("rg")
    hits = []
    if rg:
        import json as _json
        p = subprocess.run([rg, "--json", "-e", pattern, str(project)], capture_output=True, encoding="utf-8", errors="replace")
        for line in p.stdout.splitlines():
            ev = _json.loads(line)
            if ev.get("type") != "match":
                continue
            d = ev["data"]
            hits.append({"file": str(Path(d["path"]["text"]).relative_to(project)), "line": d["line_number"],
                         "text": d["lines"].get("text", "").strip()[:240]})
            if len(hits) >= limit:
                break
    else:
        rx = re.compile(pattern)
        for f in sorted(project.rglob("*.cs")):
            for n, text in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if rx.search(text):
                    hits.append({"file": str(f.relative_to(project)), "line": n, "text": text.strip()[:240]})
                    if len(hits) >= limit:
                        break
            if len(hits) >= limit:
                break
    return {"pattern": pattern, "dir": str(project), "hits": hits, "truncated": len(hits) >= limit}
