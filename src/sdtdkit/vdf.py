"""Minimal reader for Valve's KeyValues text format (libraryfolders.vdf, appmanifest_*.acf)."""

from __future__ import annotations

import re

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*|\s+')


def loads(text: str) -> dict:
    stack: list[dict] = [{}]
    key: str | None = None
    for m in _TOKEN.finditer(text):
        string, brace = m.group(1), m.group(2)
        if string is not None:
            value = string.replace("\\\\", "\\").replace('\\"', '"')
            if key is None:
                key = value
            else:
                stack[-1][key] = value
                key = None
        elif brace == "{":
            child: dict = {}
            stack[-1][key if key is not None else ""] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
    return stack[0]


def load(path) -> dict:
    with open(path, encoding="utf-8", errors="replace") as f:
        return loads(f.read())
