"""DK_TRANSITION_ALL (Level A).

A literal `transition: all`, `transition-property: all` or Tailwind
`transition-all` answers the question exactly, so this is Level A. It is
LOW: an all-property transition is a polish and performance risk, not a
defect on its own.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

PATTERN = re.compile(
    r"(?<![\w-])transition(?:-property)?\s*:\s*(?:[^;{}\n]*,\s*)?['\"]?all\b"
    r"|(?<![^\s\"'`])!?(?:[^\s\"'`]*:)?!?transition-all(?![\w-])"
)


def run(files: list[Path]) -> list[dict]:
    findings = []
    for path in files:
        raw, masked = t.read(path)
        for m in PATTERN.finditer(masked):
            findings.append(t.finding(path, raw, t.line_at(masked, m.start())))
    return findings
