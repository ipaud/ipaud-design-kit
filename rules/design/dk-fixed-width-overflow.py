"""DK_FIXED_WIDTH_OVERFLOW (Level B).

A width or min-width of 400px (25rem) or more forces horizontal scrolling at
320 CSS px unless something limits it. Skipped when the same rule block sets
max-width, when the declaration sits inside a min-width @media/@container
block, or (Tailwind) when the token has a breakpoint variant or a max-w-
utility is in the same class list, or inside a horizontal scroll container
(overflow-x-auto within three lines). Absolutely positioned decoration gets
Low confidence: it overflows only if no ancestor clips it. Fixes v0.2, which
matched max-width.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

MIN_PX = 400
REM_PX = 16
CSS_WIDTH = re.compile(r"(?<![\w(-])(?:min-)?width\s*:\s*(\d*\.?\d+)(px|rem)\b")
TW_WIDTH = re.compile(r"(?<![^\s\"'`])!?([^\s\"'`]*:)?!?(?:min-)?w-\[(\d*\.?\d+)(px|rem)\]")
SCROLL_CONTAINER = re.compile(r"overflow-(?:x-)?(?:auto|scroll)\b")
POSITIONED = re.compile(r"(?<![\w-])(?:absolute|fixed)(?![\w-])")
BREAKPOINT_VARIANT = re.compile(r"(?:^|:)(?:sm|md|lg|xl|2xl|min-\[[^\]]*\]|@[\w-]+):")


def _px(value: str, unit: str) -> float:
    return float(value) * (REM_PX if unit == "rem" else 1)


def _inside_min_width_query(masked: str, offset: int) -> bool:
    return any("min-width" in h or "width >" in h or "width>=" in h.replace(" ", "")
               for h in t.enclosing_at_rules(masked, offset))


def _in_at_rule_header(masked: str, offset: int) -> bool:
    start = max(masked.rfind("{", 0, offset), masked.rfind("}", 0, offset), masked.rfind(";", 0, offset)) + 1
    return masked[start:offset].lstrip().startswith("@")


def run(files: list[Path]) -> list[dict]:
    findings = []
    for path in files:
        raw, masked = t.read(path)
        for m in CSS_WIDTH.finditer(masked):
            if _px(m.group(1), m.group(2)) < MIN_PX or _in_at_rule_header(masked, m.start()):
                continue
            if "max-width" in t.block_at(masked, m.start())[1] or _inside_min_width_query(masked, m.start()):
                continue
            findings.append(t.finding(path, raw, t.line_at(masked, m.start())))
        for m in TW_WIDTH.finditer(masked):
            if _px(m.group(2), m.group(3)) < MIN_PX or BREAKPOINT_VARIANT.search(m.group(1) or ""):
                continue
            if re.search(r"(?<![\w-])(?:[^\s\"'`]*:)?max-w-", t.around(masked, m.start(), radius=1)):
                continue
            if SCROLL_CONTAINER.search(t.around(masked, m.start())):
                continue  # a wide table or grid inside a horizontal scroller is the fix, not the bug
            low = POSITIONED.search(t.around(masked, m.start(), radius=0))
            extra = {"confidence_override": "Low"} if low else {}
            findings.append(t.finding(path, raw, t.line_at(masked, m.start()), **extra))
    return findings
