"""Design Lab Style Comparator: the same pages before and after token edits.

The edits reach the browser only, as one constructed stylesheet added after the page loads
(capture.mjs mode "compare"); no project file changes. Each comparison keeps
screenshots a/ (as is), b/ (with the edits) and diff/ under
.ipaud/lab/compare/<run id>/, newest KEEP only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import tokens as tk
import visual

KEEP = 3
MAX_ROUTES = 10
MAX_TOKENS = 200
KINDS = ("a", "b", "diff")
# Same selectors the token reader treats as global, so the edit beats the
# project's own definition wherever the theme puts it.
SELECTORS = {"light": ':root, .light, [data-theme="light"]', "dark": ':root, .dark, [data-theme="dark"]'}


def build_css(tokens: list[dict], theme: str) -> str:
    chosen = [t for t in tokens if t["mode"] == theme]
    if not chosen:
        raise visual.CaptureError(f"no edited tokens for the {theme} theme: edit a {theme} value first")
    # A value that already ends in !important would become invalid CSS.
    body = "\n".join(f"  {t['name']}: {re.sub(r'\s*!\s*important\s*$', '', t['value'], flags=re.I)} !important;"
                     for t in chosen)
    return f"{SELECTORS[theme]} {{\n{body}\n}}\n"


def validate_job(body: dict) -> dict:
    base, routes = visual.check_target(body, MAX_ROUTES)
    viewport, theme = body.get("viewport"), body.get("theme")
    if not visual.is_viewport(viewport):
        raise visual.CaptureError("viewport: one width between 320 and 2560")
    if theme not in visual.THEMES:
        raise visual.CaptureError("theme: light or dark")
    edits = tk.validate(body.get("tokens"))  # values cannot leave their declaration
    if len(edits) > MAX_TOKENS:
        raise visual.CaptureError(f"compare at most {MAX_TOKENS} edited tokens")
    return {"base_url": base, "routes": routes, "viewport": viewport, "theme": theme,
            "tokens": [{"name": t["name"], "value": t["value"]} for t in edits if t["mode"] == theme],
            "css": build_css(edits, theme)}


def run(project: Path, body: dict, playwright_dir: str | None, node: str | None) -> dict:
    job = validate_job(body)
    st = visual.require_playwright(project, playwright_dir, node)
    parent = visual.subdir(project, "compare")
    run_id = visual.new_run_id()
    out = parent / run_id
    out.mkdir()
    result, error = visual.run_node(project, st, {**job, "mode": "compare", "out_dir": str(out)})
    pages = [p for p in (result or {}).get("pages", []) if isinstance(p, dict) and isinstance(p.get("name"), str)]
    status = "error" if error else "partial" if any(p.get("status") == "error" for p in pages) else "ok"
    record = {"job": job, "status": status, "error": error, "pages": pages,
              "blocked_requests": (result or {}).get("blocked_requests", 0)}
    visual.write_json(out / "compare.json", record)
    visual.prune(parent, KEEP)
    return {"id": run_id, **record}


def latest(project: Path) -> dict | None:
    for d in visual.run_dirs(visual.lab_dir(project) / "compare"):
        try:
            data = json.loads((d / "compare.json").read_text())
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(data, dict) and isinstance(data.get("pages"), list):
            return {**data, "id": d.name}
    return None


def image_path(project: Path, run_id: str, kind: str, name: str) -> Path | None:
    """Only screenshots this module wrote; anything else is None."""
    if kind not in KINDS or not visual.SHOT_NAME.fullmatch(name):
        return None
    d = next((d for d in visual.run_dirs(visual.lab_dir(project) / "compare") if d.name == run_id), None)
    if d is None or (d / kind).is_symlink():
        return None
    p = d / kind / name
    return p if p.is_file() and not p.is_symlink() else None
