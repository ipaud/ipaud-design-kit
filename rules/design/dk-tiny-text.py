"""DK_TINY_TEXT (Level B).

Flags literal font sizes under 12px (rem counted at 16px). Level B because
the rendered size depends on the root size, zoom and the element: a badge
counter is not body copy. 10px and below is MEDIUM; 10.x-11.x px is LOW.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

SIZE = re.compile(r"(?:font-size\s*:\s*|(?<![\w-])text-\[)(\d*\.?\d+)(px|rem)(?![\w-])")
MIN_PX = 12
MEDIUM_AT_OR_BELOW_PX = 10
REM_PX = 16


def run(files: list[Path]) -> list[dict]:
    findings = []
    for path in files:
        raw, masked = t.read(path)
        for m in SIZE.finditer(masked):
            value, unit = float(m.group(1)), m.group(2)
            px = value * REM_PX if unit == "rem" else value
            if px == 0 or px >= MIN_PX:
                continue
            extra = {"detail": f"{m.group(1)}{unit} renders at about {px:g}px. Use 12px or larger "
                               "for readable text, from the type scale in rem."}
            if px <= MEDIUM_AT_OR_BELOW_PX:
                extra["severity_override"] = "MEDIUM"
            findings.append(t.finding(path, raw, t.line_at(masked, m.start()), **extra))
    return findings
