"""DK_RADIUS_SCALE_DRIFT (Level B).

One large radius is a choice. Four or more distinct literal radii across the
scanned code means there is no scale. Counts CSS border-radius literals and
Tailwind `rounded-[..]` arbitrary values; named Tailwind steps, var() and
custom-property definitions are on a scale already. 0 and pill values
(>= 999px) are ignored. Reports the first use of each distinct value.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

THRESHOLD = 4
PILL_PX = 999
REM_PX = 16
CSS_RADIUS = re.compile(r"(?<![\w-])border(?:-[a-z]+)*-radius\s*:\s*([^;{}\n]+)")
TW_RADIUS = re.compile(r"(?<![^\s\"'`])!?(?:[^\s\"'`]*:)?!?rounded(?:-[a-z]{1,2})?-\[([^\]\s]+)\]")
LENGTH = re.compile(r"^(\d*\.?\d+)(px|rem|em)$")


def _lengths(value: str) -> list[str]:
    if "var(" in value or "calc(" in value:
        return []
    out = []
    for token in re.split(r"[\s/]+", value.replace("!important", "").strip()):
        m = LENGTH.match(token)
        if not m:
            continue
        px = float(m.group(1)) * (1 if m.group(2) == "px" else REM_PX)
        if 0 < px < PILL_PX:
            out.append(f"{px:g}px")
    return out


def run(files: list[Path]) -> list[dict]:
    occurrences = []
    for path in files:
        raw, masked = t.read(path)
        for rx in (CSS_RADIUS, TW_RADIUS):
            for m in rx.finditer(masked):
                line = t.line_at(masked, m.start())
                occurrences += [(v, path, raw, line) for v in _lengths(m.group(1))]
    return t.scale_drift(occurrences, THRESHOLD, "radii")
