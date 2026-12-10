"""DK_FOCUS_OUTLINE_REMOVED (Level B).

Removing the outline is fine when something else shows focus. A text scan
cannot see the cascade, so it looks for a replacement where one usually
lives: the same class list (within three lines, to cover cn()/cva() calls),
the same :focus rule block, or, for a base-selector removal, any :focus rule
in the scanned files that restores an outline or shadow.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

# A Tailwind token starts after whitespace, a quote or a backtick; group 1 is
# its variant prefix. `[&_.x]:outline-none` styles third-party descendants
# (chart internals), not a control, so it is skipped.
TW_REMOVE = re.compile(r"(?<![^\s\"'`])!?([^\s\"'`]*:)?!?outline-(?:none|hidden|0)(?![\w-])")
# Radix / Base UI overlay containers take programmatic focus on open and pass
# it to their first control; removing their outline is common and often fine.
OVERLAY_CONTAINER = re.compile(r"data-\[state=|data-(?:open|closed):|data-state")
# Variants that show focus. data-[selected]/aria-selected cover roving-focus
# lists (cmdk, listbox), where the highlighted item is the focus indicator.
TW_REPLACE = re.compile(
    r"(?:focus|data-\[?focus|data-\[selected|aria-selected)[^\s:\"'`]*:(?:[\w\[\]-]+:)*"
    r"(?:ring|shadow|border|bg-|underline|decoration|outline-(?!none|hidden|0(?![\w-])))"
)
CSS_REMOVE = re.compile(r"(?<![\w-])outline(?:-style)?\s*:\s*['\"]?(?:none|0)['\"]?\s*(?:!important\s*)?(?=[;}\n'\"])")
_HIDDEN = r"(?!\s*(?:none|transparent|0)\s*(?:!important\s*)?[;}\n])"
CSS_REPLACE = re.compile(
    r"(?<![\w-])(?:box-shadow|outline(?:-(?:width|color|style))?|border(?:-(?:top|right|bottom|left))?"
    r"(?:-(?:color|width|style))?|text-decoration(?:-line)?|background(?:-color)?)\s*:" + _HIDDEN
)
GLOBAL_FOCUS_RULE = re.compile(
    r":focus(?:-visible|-within)?[^{};]*\{[^}]*(?<![\w-])(?:box-shadow|outline(?:-(?:width|style|color))?)\s*:" + _HIDDEN
)


def _css_finding(masked: str, offset: int, has_global_focus: bool) -> bool:
    selector, body = t.block_at(masked, offset)
    if ":not(:focus-visible)" in selector.replace(" ", ""):
        return False  # removes only the pointer-focus ring: the recommended pattern
    if ":focus" in selector:
        rest = CSS_REMOVE.sub("", body)
        return not CSS_REPLACE.search(rest)
    return not has_global_focus


def run(files: list[Path]) -> list[dict]:
    texts = {path: t.read(path) for path in files}
    has_global_focus = any(GLOBAL_FOCUS_RULE.search(masked) for _, masked in texts.values())
    findings = []
    for path, (raw, masked) in texts.items():
        for m in TW_REMOVE.finditer(masked):
            window = t.around(masked, m.start())
            if "[&" in (m.group(1) or "") or TW_REPLACE.search(window):
                continue
            low = has_global_focus or OVERLAY_CONTAINER.search(window)
            extra = {"confidence_override": "Low"} if low else {}
            findings.append(t.finding(path, raw, t.line_at(masked, m.start()), **extra))
        for m in CSS_REMOVE.finditer(masked):
            if _css_finding(masked, m.start(), has_global_focus):
                findings.append(t.finding(path, raw, t.line_at(masked, m.start())))
    return findings
