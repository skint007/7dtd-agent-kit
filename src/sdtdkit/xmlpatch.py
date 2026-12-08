"""The game's XML patch operations, reimplemented with lxml so they can be checked offline.

Mirrors XmlPatcher / XmlPatchMethods in the game (v3.x):
- ops: append, prepend, insertAfter, insertBefore, remove, set, setattribute, removeattribute, csv,
  conditional, include (case-insensitive names).
- A patch "did not apply" exactly when its xpath matches nothing; the game logs it and carries on.
- A patch that throws (missing xpath/name/op, bad XPath, wrong node type) aborts the REST OF THAT FILE: the
  game's LoadAndPatchConfig catches the exception around the whole file. Later ops are reported as skipped.
- include: an error inside the included file is caught there; the include counts as applied only if every
  op inside applied.
- conditional: which branch the game takes depends on runtime facts (other mods, game version), so every
  branch is checked against a copy of the tree. Later ops that only match because a branch added something
  are reported as `after_conditional` so callers can treat a miss there as a warning.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

OPS = {"append", "prepend", "insertafter", "insertbefore", "remove", "set", "setattribute", "removeattribute",
       "csv", "conditional", "include"}
PARSER = etree.XMLParser(remove_blank_text=False, resolve_entities=False, no_network=True)


class PatchThrow(Exception):
    """An error the game raises as an exception (aborting the rest of the file)."""


@dataclass
class OpResult:
    op: str
    xpath: str | None
    line: int
    file: str
    matches: int
    status: str            # ok | no_match | error | unknown_op | skipped
    message: str = ""
    conditional: str | None = None   # condition text when inside a <conditional> branch
    after_conditional: bool = False

    def to_dict(self) -> dict:
        d = {"op": self.op, "xpath": self.xpath, "file": self.file, "line": self.line, "matches": self.matches,
             "status": self.status}
        if self.message:
            d["message"] = self.message
        if self.conditional:
            d["inside_conditional"] = self.conditional
        if self.after_conditional:
            d["after_conditional"] = True
        return d


@dataclass
class PatchRun:
    results: list[OpResult] = field(default_factory=list)


def parse_file(path: Path):
    return etree.parse(str(path), PARSER)


def _first_text(el) -> str | None:
    """The game reads `_patchSourceElement.FirstNode as XText`: text before any child element."""
    if el.text is not None and (el.text.strip() or len(el) == 0):
        return el.text
    return None


def _children(el):
    return [c for c in el if isinstance(c.tag, str)]


def _is_attr(node) -> bool:
    return isinstance(node, etree._ElementUnicodeResult) and node.is_attribute


def _is_text(node) -> bool:
    return isinstance(node, etree._ElementUnicodeResult) and (node.is_text or node.is_tail)


def _set_attr(node, value: str):
    node.getparent().set(node.attrname, value)


def _set_text(node, value: str):
    if node.is_tail:
        node.getparent().tail = value
    else:
        node.getparent().text = value


def _ops(tree, el, op: str, found: list):
    """Apply one op to its matches. Raises PatchThrow where the game throws."""
    if op in ("append", "prepend"):
        for node in found:
            if _is_attr(node):
                t = _first_text(el)
                if t is None:
                    raise PatchThrow(f"{op} to an attribute needs text content")
                t = t.strip()
                _set_attr(node, node + t if op == "append" else t + node)
            elif isinstance(node, etree._Element):
                for kid in _children(el):
                    if op == "append":
                        node.append(copy.deepcopy(kid))
                    else:
                        node.insert(0, copy.deepcopy(kid))  # AddFirst per child: ends up in reverse order
            else:
                raise PatchThrow(f"matched node type can not be {op}ed to")
    elif op in ("insertafter", "insertbefore"):
        for node in found:
            if not isinstance(node, etree._Element):
                continue
            kids = [copy.deepcopy(c) for c in _children(el)]
            if op == "insertafter":
                for k in reversed(kids):
                    node.addnext(k)
            else:
                for k in kids:
                    node.addprevious(k)
    elif op == "remove":
        for node in found:
            if _is_attr(node):
                raise PatchThrow("can not remove an attribute with remove; use removeattribute")
            if not isinstance(node, etree._Element):
                raise PatchThrow("matched node type can not be removed")
            _remove_keep_tail(node)
    elif op == "set":
        for node in found:
            if _is_attr(node):
                t = _first_text(el)
                if t is None:
                    raise PatchThrow("setting an attribute needs text content")
                _set_attr(node, t.strip())
            elif isinstance(node, etree._Element):
                for c in list(node):
                    node.remove(c)
                node.text = el.text
                for c in el:
                    node.append(copy.deepcopy(c))
            else:
                raise PatchThrow("matched node type can not be set")
    elif op == "setattribute":
        name = el.get("name")
        if not name:
            raise PatchThrow("setattribute needs a name attribute")
        t = _first_text(el)
        if t is None:
            raise PatchThrow("setattribute needs text content")
        for node in found:
            if not isinstance(node, etree._Element):
                raise PatchThrow("matched node is not an element")
            node.set(name, t.strip())
    elif op == "removeattribute":
        for node in found:
            if not _is_attr(node):
                raise PatchThrow("removeattribute can only remove attributes; use remove for elements")
            del node.getparent().attrib[node.attrname]
    elif op == "csv":
        _csv(el, found)


def _remove_keep_tail(node):
    parent = node.getparent()
    if parent is None:
        return
    tail = node.tail
    prev = node.getprevious()
    parent.remove(node)
    if tail and tail.strip():
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail


def _csv(el, found):
    op = (el.get("op") or "").lower()
    if op not in ("add", "remove"):
        raise PatchThrow("csv needs op='add' or op='remove'")
    delim_attr = el.get("delim")
    if delim_attr is not None and len(delim_attr) != 1 and delim_attr != "\\n":
        raise PatchThrow("csv delim must be exactly one character")
    delim = "\n" if delim_attr == "\\n" else (delim_attr or ",")
    kw = el.get("keep_whitespace")
    if kw is not None and kw.lower() not in ("true", "false"):
        raise PatchThrow("csv keep_whitespace must be true or false")
    keep_ws = (kw or "false").lower() == "true"
    t = _first_text(el)
    if t is None:
        raise PatchThrow("csv needs text content")
    items = [s.strip() for s in t.split(delim) if s.strip()]
    wild = []
    for i, item in enumerate(items):
        start, end = item.startswith("*"), item.endswith("*")
        if op == "add" and (start or end):
            raise PatchThrow("only csv op='remove' supports wildcards")
        if start:
            item = item[1:]
        if end and item:
            item = item[:-1]
        items[i] = item
        wild.append((start, end))
    for node in found:
        if not (_is_attr(node) or _is_text(node)):
            raise PatchThrow("csv works on attributes or text only")
        values = [v for v in str(node).split(delim) if v != ""]
        if not keep_ws:
            values = [v.strip() for v in values]
        for item, (start, end) in zip(items, wild):
            core = item.lower()
            if op == "add":
                if core not in (v.lower() for v in values):
                    values.append(item)
                continue

            def hit(v):
                if start and end:
                    return core in v.lower()
                if start:
                    return v.rstrip().lower().endswith(core)
                if end:
                    return v.lstrip().lower().startswith(core)
                return v.strip().lower() == core
            values = [v for v in values if not hit(v)]
        new = delim.join(values)
        if _is_attr(node):
            _set_attr(node, new)
        else:
            _set_text(node, new)


def _apply_one(tree, el, op: str, src_file: Path, mod_root: Path, run: PatchRun, cond: str | None,
               after_cond: bool) -> bool:
    """Apply one patch element. Returns True when it applied; raises PatchThrow where the game throws."""
    xp = el.get("xpath")
    line = el.sourceline or 0

    def record(matches, status="ok", msg=""):
        run.results.append(OpResult(el.tag, xp, line, src_file.as_posix(), matches, status, msg, cond, after_cond))

    if op == "conditional":
        for branch in _children(el):
            label = branch.tag + (f" {branch.get('cond')}" if branch.get("cond") else "")
            apply_root(copy.deepcopy(tree), branch, src_file, mod_root, run, (cond + " / " if cond else "") + label)
        return True
    if op == "include":
        name = el.get("filename")
        if not name:
            record(0, "error", "include needs a filename attribute (the game stops this file here)")
            raise PatchThrow("include without filename")
        inc = src_file.parent / name
        if not inc.is_file():
            record(0, "error", f"included file not found: {name} (the game stops this file here)")
            raise PatchThrow("include file missing")
        try:
            root = parse_file(inc).getroot()
        except etree.XMLSyntaxError as e:
            record(0, "error", f"included file is not valid XML: {e}")
            return False
        before = len(run.results)
        ok = apply_root(tree, root, inc, mod_root, run, cond)
        inner_ok = ok and all(r.status == "ok" for r in run.results[before:])
        record(1 if inner_ok else 0, "ok" if inner_ok else "no_match",
               "" if inner_ok else "something inside the included file did not apply")
        return inner_ok
    if xp is None:
        record(0, "error", "patch element has no xpath attribute (the game stops this file here)")
        raise PatchThrow("no xpath")
    try:
        res = tree.xpath(xp)
    except etree.XPathError as e:
        record(0, "error", f"XPath evaluation failed: {e} (the game stops this file here)")
        raise PatchThrow(str(e)) from e
    found = res if isinstance(res, list) else []
    if not found:
        record(0, "no_match")
        return False
    try:
        _ops(tree, el, op, found)
    except PatchThrow as e:
        record(len(found), "error", f"{e} (the game stops this file here)")
        raise
    record(len(found))
    return True


def apply_root(tree, root, src_file: Path, mod_root: Path, run: PatchRun, cond: str | None = None) -> bool:
    """Apply every patch element under `root` in order, like XmlPatcher.PatchXml. Returns False when the game
    would have aborted the rest of the file."""
    after_cond = False
    kids = _children(root)
    for i, el in enumerate(kids):
        op = el.tag.lower() if isinstance(el.tag, str) else ""
        if op not in OPS:
            run.results.append(OpResult(str(el.tag), el.get("xpath"), el.sourceline or 0, src_file.as_posix(), 0,
                                        "unknown_op", "the game ignores this element and logs 'Patch type unknown'",
                                        cond, after_cond))
            continue
        try:
            _apply_one(tree, el, op, src_file, mod_root, run, cond, after_cond)
        except PatchThrow:
            for rest in kids[i + 1:]:
                if isinstance(rest.tag, str):
                    run.results.append(OpResult(rest.tag, rest.get("xpath"), rest.sourceline or 0, src_file.as_posix(),
                                                0, "skipped", "not applied: the game stopped this file at an earlier error",
                                                cond, after_cond))
            return False
        if op == "conditional":
            after_cond = True
    return True


def included_files(config_dir: Path) -> set[Path]:
    out = set()
    for f in config_dir.rglob("*.xml"):
        try:
            for el in parse_file(f).iter():
                if isinstance(el.tag, str) and el.tag.lower() == "include" and el.get("filename"):
                    out.add((f.parent / el.get("filename")).resolve())
        except etree.XMLSyntaxError:
            pass
    return out
