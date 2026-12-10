"""DK_GENERIC_COPY (Level B, Confidence Low by default).

Two kinds of copy that should not ship: placeholders (lorem ipsum, "Your
Company", "John Doe"...: MEDIUM, High confidence) and stock marketing
phrases (LOW, Low confidence: a phrase list judges no context, so the AKOS
copy lens has the last word). A match inside an input's placeholder
attribute is example text and is skipped. English only.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dk_text as t  # noqa: E402

PLACEHOLDER = re.compile(
    r"\b(?:lorem ipsum|dolor sit amet|your company|company name|john doe|jane doe|placeholder text"
    r"|insert (?:your )?(?:text|copy|content) here)\b", re.I)
STOCK = re.compile(
    r"\b(?:unlock your (?:full )?potential|seamless(?:ly)? experience|supercharge your|elevate your"
    r"|take your [^.<>\"'\n]{1,35} to the next level|revolutioniz(?:e|ing) the way|unleash (?:the|your))\b", re.I)
IN_PLACEHOLDER_ATTR = re.compile(r"placeholder\s*=\s*\{?\s*[\"'`][^\"'`]*$", re.I)


def run(files: list[Path]) -> list[dict]:
    findings = []
    for path in files:
        raw, masked = t.read(path)
        lines_seen = set()  # one finding per line; placeholders are checked first and win
        for rx, extra in ((PLACEHOLDER, {"severity_override": "MEDIUM", "confidence_override": "High"}), (STOCK, {})):
            for m in rx.finditer(masked):
                line_start = masked.rfind("\n", 0, m.start()) + 1
                line = t.line_at(masked, m.start())
                if line in lines_seen or IN_PLACEHOLDER_ATTR.search(masked[line_start:m.start()]):
                    continue
                lines_seen.add(line)
                findings.append(t.finding(path, raw, line, **extra))
    return findings
