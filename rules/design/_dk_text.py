"""Shared helpers for the Design Kit detectors. Not a rule: it has no registry.

Detectors read source text, blank out comments (keeping offsets and line
numbers), and report evidence with the original line as the snippet.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

JS_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro"}
LINE_COMMENT_SUFFIXES = JS_SUFFIXES | {".scss", ".sass", ".less"}
# One pass: a string (group 1) is kept as is, so `"**/*.tsx"` or `"//cdn"`
# never opens a comment; a comment (group 2) is blanked. Single and double
# quoted strings stop at a newline, so an apostrophe in prose costs at most
# the rest of its line.
_STRING = r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)"""
_WITH_LINE = re.compile(_STRING + r"|(/\*.*?\*/|<!--.*?-->|//[^\n]*)", re.S)
_BLOCK_ONLY = re.compile(_STRING + r"|(/\*.*?\*/|<!--.*?-->)", re.S)
SNIPPET_MAX = 200


def _blank(match: re.Match) -> str:
    if match.group(1) is not None:
        return match.group(1)
    return re.sub(r"[^\n]", " ", match.group(2))


def read(path: Path) -> tuple[str, str]:
    """Return (raw, masked) text. OSError escapes on purpose: an unreadable
    file is a scan error for the runner, never an empty, clean result."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    lexer = _WITH_LINE if path.suffix.lower() in LINE_COMMENT_SUFFIXES else _BLOCK_ONLY
    return raw, lexer.sub(_blank, raw)


@lru_cache(maxsize=16)
def _lines(text: str) -> list[str]:
    # split("\n"), not splitlines(): line numbers count "\n" only (line_at).
    return text.split("\n")


def line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def around(text: str, offset: int, radius: int = 3) -> str:
    """The lines within `radius` of the offset: enough to see a whole class
    list or a cn()/cva() call that wraps."""
    lines = _lines(text)
    n = line_at(text, offset) - 1
    return "\n".join(lines[max(0, n - radius): n + radius + 1])


def block_at(text: str, offset: int) -> tuple[str, str]:
    """(selector, body) of the innermost CSS rule block containing offset."""
    open_ = text.rfind("{", 0, offset)
    if open_ < 0:
        return "", text
    close = text.find("}", offset)
    selector_start = max(text.rfind("}", 0, open_), text.rfind(";", 0, open_), text.rfind("{", 0, open_)) + 1
    return text[selector_start:open_].strip(), text[open_ + 1: close if close >= 0 else len(text)]


def finding(path: Path, raw: str, line: int, **extra) -> dict:
    snippet = _lines(raw)[line - 1].strip()[:SNIPPET_MAX] if raw else ""
    return {"evidence": [{"path": str(path), "line_start": line, "line_end": line, "snippet": snippet}], **extra}
