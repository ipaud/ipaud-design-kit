"""DK_IMPORTANT (Level A).

Every `!important` outside the places it belongs: user-preference and
output media blocks (prefers-reduced-motion, prefers-contrast,
forced-colors, print) and visually-hidden utilities. Text answers that
exactly, so Level A; LOW, because it is a maintainability cost, not a
defect users see. One finding per file, every line in the detail.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

IMPORTANT = re.compile(r"!\s*important\b", re.I)
LEGIT_AT_RULE = re.compile(r"prefers-reduced-motion|prefers-contrast|forced-colors|\bprint\b")
LEGIT_SELECTOR = re.compile(r"sr-only|visually-hidden|\[hidden\]")
# `animation: none !important` / `transition: none !important` switch motion off
# from a state the script sets (a data attribute): the reduced-motion intent.
MOTION_OFF = re.compile(r"(?:animation|transition)(?:-[a-z]+)?\s*:\s*(?:none|0s?)\s*$")
ADVICE = "Fix the specificity or use cascade layers; keep !important for utilities and user-preference overrides."


def run(files: list[Path]) -> list[dict]:
    findings = []
    for path in files:
        raw, masked = t.read(path)
        lines = []
        for m in IMPORTANT.finditer(masked):
            if any(LEGIT_AT_RULE.search(h) for h in t.enclosing_at_rules(masked, m.start())):
                continue
            if LEGIT_SELECTOR.search(t.block_at(masked, m.start())[0]):
                continue
            decl_start = max(masked.rfind(c, 0, m.start()) for c in "{;") + 1
            if MOTION_OFF.search(masked[decl_start:m.start()].strip()):
                continue
            lines.append(t.line_at(masked, m.start()))
        findings += t.per_file(path, raw, lines, "!important declarations", ADVICE)
    return findings
