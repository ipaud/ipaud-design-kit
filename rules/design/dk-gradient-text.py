"""DK_GRADIENT_TEXT (Level B).

Gradient text is a valid direction. Its risks are what a text scan can see:
transparent text with no solid colour to fall back on, and a contrast that
changes along the gradient. Fires on Tailwind `bg-clip-text text-transparent`
with a gradient in the same class list, or a CSS block with
`background-clip: text`, a gradient and no solid `color`.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

TW_CLIP = re.compile(r"(?<![^\s\"'`])(?:[^\s\"'`]*:)?bg-clip-text(?![\w-])")
TW_GRADIENT = re.compile(r"bg-(?:gradient|linear|radial|conic)-")
TW_GUARD = re.compile(r"forced-colors:|supports-\[")
CSS_CLIP = re.compile(r"(?<![\w-])(?:-webkit-)?background-clip\s*:\s*text\b")
CSS_SOLID_COLOR = re.compile(r"(?<![\w-])color\s*:(?!\s*(?:transparent|inherit|currentcolor)\b)", re.I)
GLOBAL_GUARD = re.compile(r"@supports[^{]*background-clip|forced-colors")


def run(files: list[Path]) -> list[dict]:
    texts = {path: t.read(path) for path in files}
    has_guard = any(GLOBAL_GUARD.search(masked) for _, masked in texts.values())
    findings = []
    for path, (raw, masked) in texts.items():
        for m in TW_CLIP.finditer(masked):
            window = t.around(masked, m.start(), radius=1)
            if "text-transparent" in window and TW_GRADIENT.search(window) and not TW_GUARD.search(window):
                findings.append(t.finding(path, raw, t.line_at(masked, m.start())))
        if has_guard:
            continue
        seen_blocks = set()
        for m in CSS_CLIP.finditer(masked):
            open_ = masked.rfind("{", 0, m.start())
            if open_ in seen_blocks:
                continue  # -webkit- and unprefixed in one block: one finding
            seen_blocks.add(open_)
            _, body = t.block_at(masked, m.start())
            if "gradient(" in body and not CSS_SOLID_COLOR.search(body):
                findings.append(t.finding(path, raw, t.line_at(masked, m.start())))
    return findings
