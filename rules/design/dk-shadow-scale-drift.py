"""DK_SHADOW_SCALE_DRIFT (Level B).

A heavy shadow is a choice (see the profile's `depth` axis). Four or more
distinct literal shadows across the scanned code means elevation has no
system. Counts CSS box-shadow literals and Tailwind `shadow-[..]`; named
Tailwind steps, var(), none and custom-property definitions are excluded.
Reports the first use of each distinct value.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

THRESHOLD = 4
CSS_SHADOW = re.compile(r"(?<![\w-])box-shadow\s*:\s*([^;{}\n]+)")
TW_SHADOW = re.compile(r"(?<![^\s\"'`])!?(?:[^\s\"'`]*:)?!?shadow-\[([^\]\s]+)\]")
NOT_LITERAL = re.compile(r"^(?:none|inherit|initial|unset|revert)$|var\(", re.I)


def _normalize(value: str) -> str | None:
    value = re.sub(r"\s+", " ", value.replace("_", " ").replace("!important", "")).strip().lower()
    return None if not value or NOT_LITERAL.search(value) else value


def run(files: list[Path]) -> list[dict]:
    occurrences = []
    for path in files:
        raw, masked = t.read(path)
        for rx in (CSS_SHADOW, TW_SHADOW):
            for m in rx.finditer(masked):
                value = _normalize(m.group(1))
                if value:
                    occurrences.append((value, path, raw, t.line_at(masked, m.start())))
    return t.scale_drift(occurrences, THRESHOLD, "shadows")
