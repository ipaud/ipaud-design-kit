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


MINIFIED_MIN_BYTES = 2000
MINIFIED_AVG_LINE = 1000


def is_minified(raw: str) -> bool:
    """Generated bundles (minified CSS, exported HTML) repeat the source; scanning
    them doubles findings at unreadable locations."""
    return len(raw) > MINIFIED_MIN_BYTES and len(raw) / (raw.count("\n") + 1) > MINIFIED_AVG_LINE


def read(path: Path) -> tuple[str, str]:
    """Return (raw, masked) text; ("", "") for a minified or generated bundle.
    OSError escapes on purpose: an unreadable file is a scan error for the
    runner, never an empty, clean result."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    if is_minified(raw):
        return "", ""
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


@lru_cache(maxsize=16)
def at_blocks(text: str) -> tuple[tuple[str, int, int], ...]:
    """(header, open, close) for every `@...{ }` block, e.g. @media and @supports.
    Brace matching over masked text: strings are kept, so a brace inside a JS
    string can shift a JS block, but @-rule headers only occur in CSS."""
    blocks, stack, boundary = [], [], 0
    for i, ch in enumerate(text):
        if ch == "{":
            stack.append((text[boundary:i].strip(), i))
            boundary = i + 1
        elif ch == "}":
            if stack:
                header, start = stack.pop()
                if header.startswith("@"):
                    blocks.append((header, start, i))
            boundary = i + 1
        elif ch == ";":
            boundary = i + 1
    return tuple(blocks)


def enclosing_at_rules(text: str, offset: int) -> list[str]:
    return [h for h, start, end in at_blocks(text) if start < offset < end]


def per_file(path: Path, raw: str, lines: list[int], what: str, advice: str) -> list[dict]:
    """One finding per file for rules where the file, not the line, is the unit
    of work: evidence at the first use, every line listed in the detail."""
    if not lines:
        return []
    lines = sorted(set(lines))
    shown = ", ".join(map(str, lines[:10])) + (", ..." if len(lines) > 10 else "")
    return [finding(path, raw, lines[0], detail=f"{len(lines)} {what} in this file (lines {shown}). {advice}")]


def scale_drift(occurrences: list[tuple[str, Path, str, int]], threshold: int, what: str) -> list[dict]:
    """occurrences: (normalized value, path, raw text, line). When `threshold`
    or more distinct literal values exist across the scan, report one finding
    per file that introduces values (its first such line as evidence, the
    values and lines in the detail); below it, the project is on a scale."""
    first: dict[str, tuple[Path, str, int]] = {}
    for value, path, raw, line in occurrences:
        first.setdefault(value, (path, raw, line))
    if len(first) < threshold:
        return []
    by_file: dict[Path, list[tuple[int, str]]] = {}
    raws: dict[Path, str] = {}
    for value, (path, raw, line) in first.items():
        by_file.setdefault(path, []).append((line, value))
        raws[path] = raw
    findings = []
    for path, uses in by_file.items():
        uses.sort()
        listed = "; ".join(f"{v} (line {n})" for n, v in uses[:8]) + ("; ..." if len(uses) > 8 else "")
        findings.append(finding(path, raws[path], uses[0][0], detail=(
            f"{len(first)} distinct literal {what} across the scan; this file introduces {len(uses)}: {listed}. "
            f"Pick {what} from a named scale (tokens) and reuse them.")))
    return findings
