"""DK_RAW_COLOR (Level B).

A literal colour (hex, rgb(), hsl(), oklch()...) used directly in a colour
property or a Tailwind arbitrary value, instead of a token. Custom-property
definitions (`--brand: #0a7`) and Tailwind v4 `@theme` entries are where
literals belong, so they never match. box-shadow colours are left to
DK_SHADOW_SCALE_DRIFT. SVG fill/stroke attributes are not read.
One finding per file (the file is the unit of work), every line in the detail.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

LITERAL = r"(?:#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb)\()"
CSS_COLOR = re.compile(
    r"(?<![\w-])(?:color|background(?:-color)?|border(?:-(?:top|right|bottom|left|inline|block))?(?:-color)?"
    r"|outline(?:-color)?|fill|stroke|text-decoration-color|caret-color|accent-color)\s*:\s*['\"]?[^;{}\n]*?"
    + LITERAL
)
TW_COLOR = re.compile(
    r"(?<![^\s\"'`])!?(?:[^\s\"'`]*:)?!?(?:bg|text|border(?:-[trblxyse])?|ring|ring-offset|outline|fill|stroke"
    r"|from|via|to|decoration|caret|accent|placeholder|divide)-\[" + LITERAL
)


ADVICE = ("Define each colour once as a semantic token (custom property or theme entry) and reference it, "
          "so themes and contrast fixes happen in one place.")


def run(files: list[Path]) -> list[dict]:
    findings = []
    for path in files:
        raw, masked = t.read(path)
        lines = [t.line_at(masked, m.start()) for rx in (CSS_COLOR, TW_COLOR) for m in rx.finditer(masked)]
        findings += t.per_file(path, raw, lines, "lines with literal colours", ADVICE)
    return findings
