"""The game's XML patch operations, reimplemented with lxml so they can be checked offline.

Mirrors XmlPatcher / XmlPatchMethods in the game (v3.x):
- ops: append, prepend, insertAfter, insertBefore, remove, set, setattribute, removeattribute, csv,
  conditional, include (case-insensitive names).
- A patch "did not apply" exactly when its xpath matches nothing; the game logs it and carries on.
- A patch that throws (missing xpath/name/op, bad XPath, wrong node type) aborts the REST OF THAT FILE: the
  game's LoadAndPatchConfig catches the exception around the whole file. Later ops are reported as skipped.
- include: an error inside the included file is caught there; the include counts as applied only if every
  op inside applied.
- conditional: for linting (no `PatchRun.when`), which branch the game takes depends on runtime facts (other
  mods, game version), so every branch is checked against a copy of the tree. Later ops that only match because a
  branch added something are reported as `after_conditional` so callers can treat a miss there as a warning.
  With `PatchRun.when` (a Conditions), the branch the game would take is applied to the tree itself.
"""

from __future__ import annotations

import copy
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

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
    # Set these to apply patches as the game does rather than lint them: `when` picks each conditional's branch,
    # `mod_name` rewrites "@modfolder:" to "@modfolder(<name>):" as the game does on reading a patch file, and
    # `read` collects each patch file read (path -> mtime_ns) so a cache can tell when to rebuild.
    when: Callable[[str, object], bool | None] | None = None
    mod_name: str | None = None
    read: dict[str, int | None] | None = None


def parse_file(path: Path):
    return etree.parse(str(path), PARSER)


def mtime(path) -> int | None:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def read_patch(path: Path, run: PatchRun):
    """A mod's patch file as the game reads it (ReadPatchXmlWithFixedModFolders)."""
    if run.read is not None:
        run.read[str(path)] = mtime(path)
    if not run.mod_name:
        return parse_file(path)
    text = path.read_bytes().replace(b"@modfolder:", f"@modfolder({run.mod_name}):".encode())
    return etree.ElementTree(etree.fromstring(text, PARSER, base_url=str(path)))


def from_document(xp: str) -> str:
    """`xp` as the game evaluates it, from the document node (XDocument.XPathEvaluate), where lxml starts from the
    root element: each relative location path in a union ("blocks/block", "./blocks") becomes absolute."""
    parts, depth, quote, start = [], 0, None, 0
    for i, ch in enumerate(xp):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        elif ch == "|" and depth == 0:
            parts.append(xp[start:i])
            start = i + 1
    parts.append(xp[start:])
    out = []
    for part in parts:
        body = part.lstrip()
        if body.startswith("./"):
            body = body[1:]
        elif re.match(r"[A-Za-z_*@]", body) and not re.match(r"[\w.-]+\s*\(", body):   # a step, not a function call
            body = "/" + body
        out.append(part[:len(part) - len(part.lstrip())] + body)
    return "|".join(out)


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

    if op == "conditional" and run.when is not None:
        try:
            branch = active_branch(tree, el, run.when)
        except PatchThrow as e:
            record(0, "error", f"{e} (the game stops this file here)")
            raise
        # The game doesn't catch errors inside the branch: one stops the rest of the whole file.
        return branch is None or apply_root(tree, branch, src_file, mod_root, run, cond, reraise=True)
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
        if run.read is not None:
            run.read[str(inc)] = mtime(inc)                 # rebuild once a missing include appears
        if not inc.is_file():
            record(0, "error", f"included file not found: {name} (the game stops this file here)")
            raise PatchThrow("include file missing")
        try:
            root = read_patch(inc, run).getroot()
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
        res = tree.xpath(from_document(xp))
    except etree.XPathError as e:
        record(0, "error", f"XPath evaluation failed: {e} (the game stops this file here)")
        raise PatchThrow(str(e)) from e
    found = res if isinstance(res, list) else []
    if not found:
        record(0, "no_match")
        return False
    try:
        _ops(tree, el, op, found)
    except (PatchThrow, ValueError, TypeError) as e:         # lxml refuses what the game throws on (a bad name)
        record(len(found), "error", f"{e} (the game stops this file here)")
        raise e if isinstance(e, PatchThrow) else PatchThrow(str(e)) from e
    record(len(found))
    return True


def apply_root(tree, root, src_file: Path, mod_root: Path, run: PatchRun, cond: str | None = None,
               reraise: bool = False) -> bool:
    """Apply every patch element under `root` in order, like XmlPatcher.PatchXml. Returns False when the game
    would have aborted the rest of the file (or raises PatchThrow with `reraise`, for a conditional's branch)."""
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
            if reraise:
                raise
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


# --- conditionals, evaluated the way the game does --------------------------------------------------------------

def active_branch(tree, el, when: Callable[[str, object], bool | None]):
    """The <if>/<else> child the game takes (XmlPatchConditionEvaluator.FindActiveConditionalBranchElement), or None.
    An <if> whose cond `when` can't decide (None) counts as taken."""
    for kid in _children(el):
        tag = kid.tag.lower()
        if tag == "if":
            if kid.get("cond") is None:
                raise PatchThrow("an <if> in a conditional needs a cond attribute")
            if when(kid.get("cond"), tree) is not False:
                return kid
        elif tag == "else":
            return kid
        else:
            raise PatchThrow(f"unexpected <{kid.tag}> in a conditional")
    return None


def resolve_conditionals(tree, when) -> None:
    """Replace each <conditional> left in a patched config file with its active branch's contents, as the game does
    at world load (XmlPatcher.ApplyConditionalXmlBlocks): the host's first, then the client's, with the game's own
    XPaths. One that errors is dropped."""
    host = ("//conditional[(@evaluator='host' or not(@evaluator)) and "
            "not(ancestor::conditional[@evaluator='host' or not(@evaluator)])]")
    client = "//conditional[@evaluator='client' and not(ancestor::conditional)]"
    for xpath in (host, client):
        while found := tree.xpath(xpath):
            _resolve(tree, found, when)


def _resolve(tree, found, when) -> None:
    for el in found:
        try:
            branch = active_branch(tree, el, when)
        except PatchThrow:
            branch = None
        for kid in reversed(_children(branch) if branch is not None else []):
            el.addnext(copy.deepcopy(kid))
        _remove_keep_tail(el)


_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|'((?:[^'\\]|\\.)*)'|([A-Za-z_]\w*)|(&&|\|\||==|!=|<>|<=|>=|[=<>!+\-*/%(),?:]))")
_KEYWORDS = {"and": "&&", "or": "||", "not": "!"}
# The game's own functions (XmlPatchConditionEvaluator.NCalcEvaluateFunction) that need a running game.
RUNTIME = frozenset({"serverinfo", "gamepref", "event", "time_minutes", "game_loaded", "has_entitlement"})
OFFLINE = frozenset({"mod_loaded", "mod_version", "game_version", "version", "xpath"})


class _Unknown:
    """A value the kit can't know offline; it spreads through operators (three-valued and/or)."""


UNKNOWN = _Unknown()


class Conditions:
    """Evaluates an <if cond="..."> the way the game's NCalc expressions do, offline.

    mod_loaded and mod_version read `mods` (ModInfo Name -> Version tuple or None), game_version() calls `game`
    (the installed build as (release, major, minor, build), or None when unknown), version() and xpath() work as in
    game, as do NCalc's if(), in() and ternaries. A bare name is a parameter, so null (`xpath('...') != null`). The
    RUNTIME functions depend on a running game or server, so an expression that needs one can't be told,
    as do NCalc's maths built-ins, valid syntax the kit doesn't read ([params], bitwise operators) and comparisons between mismatched types. Strings compare case-sensitively (the game's IgnoreCase
    option covers function names only). Errors the game itself throws on (bad syntax, an unknown function, wrong
    argument count, a non-boolean result) raise PatchThrow. Versions compare like System.Version: missing parts are -1."""

    def __init__(self, mods: dict[str, tuple | None], game: Callable[[], tuple | None], unknown: bool = True):
        self.mods, self.game, self.unknown = mods, game, unknown
        self.unsure = False

    def __call__(self, expr: str, tree) -> bool:
        """Whether the condition holds, or `unknown` when it can't be told offline (`unsure` is then set)."""
        v = self._holds(expr, tree)
        if v is None:
            self.unsure = True
            return self.unknown
        return v

    def _holds(self, expr: str, tree) -> bool | None:
        try:
            ast = _Parser(expr).parse()
        except _Unsupported:
            return None
        except ValueError as e:                             # NCalc fails to parse it, and the game stops the file
            raise PatchThrow(f"conditional expression doesn't parse: {expr} ({e})") from e
        try:
            v = self._eval(ast, tree)
        except PatchThrow:
            raise
        except Exception as e:                              # the game wraps any evaluation error the same way
            raise PatchThrow(f"error evaluating conditional expression {expr}: {e}") from e
        if v is UNKNOWN:
            return None
        if not isinstance(v, bool):
            raise PatchThrow(f"conditional expression did not evaluate to a boolean: {expr}")
        return v

    def _eval(self, n, tree):
        kind = n[0]
        if kind == "lit":
            return n[1]
        if kind == "not":
            v = self._eval(n[1], tree)
            return (not v) if isinstance(v, bool) else UNKNOWN
        if kind in ("&&", "||"):
            a = self._eval(n[1], tree)
            stop = kind == "||"                             # true || ... and false && ... decide on their own
            if a is stop:
                return stop
            b = self._eval(n[2], tree)
            if b is stop:
                return stop
            return (not stop) if isinstance(a, bool) and isinstance(b, bool) else UNKNOWN
        if kind == "neg":
            v = self._eval(n[1], tree)
            return -v if isinstance(v, (int, float)) and not isinstance(v, bool) else UNKNOWN
        if kind == "call" and n[1].lower() == "if":           # NCalc's if(test, then, else): only one side runs
            if len(n[2]) != 3:
                _throw("if() takes three arguments")
            test = self._eval(n[2][0], tree)
            return self._eval(n[2][1 if test else 2], tree) if isinstance(test, bool) else UNKNOWN
        if kind == "call" and n[1].lower() == "in":           # NCalc's in(value, a, b, ...)
            v, *opts = [self._eval(a, tree) for a in n[2]]
            if v is UNKNOWN or UNKNOWN in opts:
                return UNKNOWN
            return any(type(o) is type(v) and o == v for o in opts)
        if kind == "call":
            return self._call(n[1], [self._eval(a, tree) for a in n[2]], tree)
        a, b = self._eval(n[1], tree), self._eval(n[2], tree)
        if a is UNKNOWN or b is UNKNOWN:
            return UNKNOWN
        num = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b))
        if kind in ("==", "!="):
            same = a == b if num or type(a) is type(b) or None in (a, b) else False
            return same if kind == "==" else not same
        if kind in ("<", "<=", ">", ">="):
            if not (num or (type(a) is type(b) and isinstance(a, (str, tuple)))):
                return UNKNOWN
            return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[kind]
        if num:
            try:
                return {"+": a + b, "-": a - b, "*": a * b, "/": a / b, "%": a % b}[kind]
            except ZeroDivisionError:
                return UNKNOWN
        return a + b if kind == "+" and isinstance(a, str) and isinstance(b, str) else UNKNOWN

    def _call(self, name: str, args: list, tree):
        fn = name.lower()
        if fn in RUNTIME:
            return UNKNOWN
        if fn not in OFFLINE:
            return UNKNOWN if fn in _NCALC_BUILTINS else _throw(f"unknown function {name}() in a conditional")
        if any(a is UNKNOWN for a in args):
            return UNKNOWN
        if fn == "version":
            if not 2 <= len(args) <= 4 or not all(type(a) is int for a in args):
                _throw("version() takes 2 to 4 whole numbers")
            return _version(args)
        if fn == "game_version":
            if args:
                _throw("game_version() takes no arguments")
            v = self.game()
            return UNKNOWN if v is None else _version(v)
        if len(args) != 1 or not isinstance(args[0], str):
            _throw(f"{fn}() takes one string")
        arg = args[0].strip()
        if fn == "mod_loaded":
            return arg in self.mods                         # ModManager.ModLoaded: an exact ModInfo Name
        if fn == "mod_version":
            return _version(self.mods.get(arg) or (0, 0))
        try:
            found = tree.xpath(from_document(args[0]))
        except etree.XPathError as e:
            raise PatchThrow(f"xpath() in a conditional failed: {e}") from e
        found = found if isinstance(found, list) else []
        if not found:
            return None
        if len(found) > 1:
            return "More than one match"
        hit = found[0]
        if _is_attr(hit):
            return f'{hit.attrname}="{hit}"'
        return etree.tostring(hit, encoding="unicode", with_tail=False) if isinstance(hit, etree._Element) else str(hit)


_NCALC_BUILTINS = frozenset({"abs", "acos", "asin", "atan", "ceiling", "cos", "exp", "floor", "ieeeremainder", "log",
                             "log10", "pow", "round", "sign", "sin", "sqrt", "tan", "truncate", "max", "min"})


def _throw(msg: str):
    raise PatchThrow(msg)


def _version(parts) -> tuple:
    return tuple(parts) + (-1,) * (4 - len(parts))


# One part of a Version as int.TryParse reads it with NumberStyles.Integer: ASCII digits, a sign, whitespace round them.
VERSION_PART = re.compile(r"[\t\n\x0b\f\r ]*([+-]?)([0-9]+)[\t\n\x0b\f\r ]*")
INT32_MAX = 2**31 - 1


def parse_version(text: str | None) -> tuple | None:
    """A ModInfo Version the way System.Version.TryParse reads it: two to four parts split on '.', each a whole
    number from 0 up to int32's largest, or None."""
    parts = []
    for p in (text or "").split("."):
        m = VERSION_PART.fullmatch(p)
        if not m:
            return None
        digits = m[2].lstrip("0") or "0"
        if len(digits) > 10:                # past int32, and maybe past what int() will read
            return None
        n = int(digits) * (-1 if m[1] == "-" else 1)                    # "-0" is 0, as in game
        if not 0 <= n <= INT32_MAX:
            return None
        parts.append(n)
    return tuple(parts) if 2 <= len(parts) <= 4 else None


class _Unsupported(ValueError):
    """Valid NCalc the kit doesn't read; any other ValueError from _Parser is a syntax error, as in game."""


class _Parser:
    """NCalc's operators, loosest first: or, and, equality, comparison, + -, * / %, unary not and minus."""
    LEVELS = (("||",), ("&&",), ("==", "=", "!=", "<>"), ("<", "<=", ">", ">="), ("+", "-"), ("*", "/", "%"))

    def __init__(self, text: str):
        self.toks, pos = [], 0
        text = text.rstrip()
        while pos < len(text):
            m = _TOKEN.match(text, pos)
            if not m:
                raise _Unsupported(text[pos:])      # [params] and bitwise operators: valid NCalc, not read here
            num, string, word, op = m.groups()
            if num is not None:
                self.toks.append(("lit", float(num) if "." in num else int(num)))
            elif string is not None:
                self.toks.append(("lit", re.sub(r"\\(.)", r"\1", string)))
            elif word is not None and word.lower() in ("true", "false"):
                self.toks.append(("lit", word.lower() == "true"))
            elif word is not None and word.lower() in _KEYWORDS:
                self.toks.append(("op", _KEYWORDS[word.lower()]))
            elif word is not None and not text[m.end():].lstrip().startswith("("):
                self.toks.append(("lit", None))             # a parameter: null (EvaluateOptions.AllowNullParameter)
            elif word is not None:
                self.toks.append(("name", word))
            else:
                self.toks.append(("op", op))
            pos = m.end()
        self.i = 0

    def parse(self):
        node = self._ternary()
        if self.i != len(self.toks):
            raise ValueError("trailing input")
        return node

    def _ternary(self):
        """test ? then : else, NCalc's loosest operator."""
        node = self._level(0)
        if self._peek("?"):
            self._take()
            then = self._ternary()
            if not self._peek(":"):
                raise ValueError("missing :")
            self._take()
            node = ("call", "if", [node, then, self._ternary()])
        return node

    def _peek(self, *ops):
        return self.i < len(self.toks) and self.toks[self.i][0] == "op" and self.toks[self.i][1] in ops

    def _take(self):
        self.i += 1
        return self.toks[self.i - 1]

    def _level(self, depth):
        if depth == len(self.LEVELS):
            return self._unary()
        node = self._level(depth + 1)
        while self._peek(*self.LEVELS[depth]):
            op = self._take()[1]
            node = ({"=": "==", "<>": "!="}.get(op, op), node, self._level(depth + 1))
        return node

    def _unary(self):
        if self._peek("!"):
            self._take()
            return ("not", self._unary())
        if self._peek("-"):
            self._take()
            return ("neg", self._unary())
        if self.i >= len(self.toks):
            raise ValueError("unexpected end")
        kind, val = self._take()
        if kind == "lit":
            return ("lit", val)
        if kind == "op" and val == "(":
            node = self._ternary()
            if not self._peek(")"):
                raise ValueError("missing )")
            self._take()
            return node
        if kind == "name" and self._peek("("):
            self._take()
            args = []
            if not self._peek(")"):
                args.append(self._ternary())
                while self._peek(","):
                    self._take()
                    args.append(self._ternary())
            if not self._peek(")"):
                raise ValueError("missing )")
            self._take()
            return ("call", val, args)
        raise ValueError(f"unexpected {val!r}")
