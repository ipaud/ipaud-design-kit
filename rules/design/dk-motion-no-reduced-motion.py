"""DK_MOTION_NO_REDUCED_MOTION (Level B).

Flags looping motion (infinite CSS animations, Tailwind animate-spin/pulse/
bounce/ping) when no reduced-motion handling appears anywhere in the scanned
files. Cross-file on purpose: the media query usually lives in a global
stylesheet, not next to the animation.
ponytail: one guard anywhere clears the whole scan; per-element coverage
needs the rendered page (Playwright), not text.
Spinners and pulses (skeletons) default to LOW: loading feedback is usually essential motion.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

CSS_LOOP = re.compile(r"(?<![\w-])animation(?:-iteration-count)?\s*:[^;{}]*\binfinite\b")
TW_LOOP = re.compile(r"(?<![^\s\"'`])!?([^\s\"'`]*:)?!?animate-(spin|pulse|bounce|ping|\[[^\]]*infinite[^\]]*\])(?![\w-])")
LOADING_LOOPS = {"spin", "pulse"}  # spinners and skeletons: usually essential, so LOW
GUARD = re.compile(r"prefers-reduced-motion|motion-reduce:|useReducedMotion|reducedMotion")


def run(files: list[Path]) -> list[dict]:
    texts = {path: t.read(path) for path in files}
    if any(GUARD.search(masked) for _, masked in texts.values()):
        return []
    findings = []
    for path, (raw, masked) in texts.items():
        for m in CSS_LOOP.finditer(masked):
            findings.append(t.finding(path, raw, t.line_at(masked, m.start())))
        for m in TW_LOOP.finditer(masked):
            if "motion-safe:" in (m.group(1) or ""):
                continue
            extra = {"severity_override": "LOW"} if m.group(2) in LOADING_LOOPS else {}
            findings.append(t.finding(path, raw, t.line_at(masked, m.start()), **extra))
    return findings
