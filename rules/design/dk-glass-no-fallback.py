"""DK_GLASS_NO_FALLBACK (Level B, Confidence Low).

Translucent material is a legitimate direction (see the design profiles);
this rule never calls it wrong. It asks for the two things a text scan can
see are missing: a fallback (@supports, or a Tailwind supports-[..] variant
in the same class list) or prefers-reduced-transparency handling. Contrast
over moving content needs the rendered page.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

CSS_GLASS = re.compile(r"(?<![\w-])backdrop-filter\s*:(?!\s*none\b)")
TW_GLASS = re.compile(r"(?<![^\s\"'`])!?([^\s\"'`]*:)?!?backdrop-(?:blur|saturate|brightness|contrast)(?!-none)(?:-[\w\[\].%-]+)?(?![\w-])")
GLOBAL_GUARD = re.compile(r"@supports[^{]*backdrop-filter|prefers-reduced-transparency")
TW_GUARD = re.compile(r"supports-\[[^\]]*backdrop|supports-backdrop|prefers-reduced-transparency")
# A background at 85% opacity or more reads the same with or without the blur,
# so it is its own fallback. Tailwind `bg-x/90`, `bg-x/[.9]`; CSS rgba()/hsla()
# or `/ a` alpha, or a background with no alpha at all.
NEAR_OPAQUE = 0.85
TW_BG_ALPHA = re.compile(r"(?<![^\s\"'`])(?:[^\s\"'`]*:)?bg-[\w-]+/(?:(\d{1,3})|\[(0?\.\d+|\d+%)\])")
CSS_BG = re.compile(r"background(?:-color)?\s*:\s*([^;}]+)")
CSS_ALPHA = re.compile(r"(?:rgba?|hsla?)\([^)]*[,/]\s*(0?\.\d+|[01]|\d+%)\s*\)")
UNKNOWN_BG = re.compile(r"var\(|color-mix\(|transparent|inherit|currentcolor", re.I)


def _alpha(raw: str) -> float:
    return float(raw[:-1]) / 100 if raw.endswith("%") else float(raw)


def _tw_near_opaque(window: str) -> bool:
    for m in TW_BG_ALPHA.finditer(window):
        alpha = int(m.group(1)) / 100 if m.group(1) else _alpha(m.group(2))
        if alpha >= NEAR_OPAQUE:
            return True
    return False


def _css_near_opaque(body: str) -> bool:
    for m in CSS_BG.finditer(body):
        alphas = [_alpha(a) for a in CSS_ALPHA.findall(m.group(1))]
        if not alphas and not UNKNOWN_BG.search(m.group(1)):
            return True  # opaque background: the blur is decoration only
        if alphas and min(alphas) >= NEAR_OPAQUE:
            return True
    return False


def run(files: list[Path]) -> list[dict]:
    texts = {path: t.read(path) for path in files}
    if any(GLOBAL_GUARD.search(masked) for _, masked in texts.values()):
        return []
    findings = []
    for path, (raw, masked) in texts.items():
        for m in CSS_GLASS.finditer(masked):
            if _css_near_opaque(t.block_at(masked, m.start())[1]):
                continue
            findings.append(t.finding(path, raw, t.line_at(masked, m.start())))
        for m in TW_GLASS.finditer(masked):
            window = t.around(masked, m.start())
            if "supports-" in (m.group(1) or "") or TW_GUARD.search(window) or _tw_near_opaque(window):
                continue
            findings.append(t.finding(path, raw, t.line_at(masked, m.start())))
    return findings
