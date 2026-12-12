"""Element harness: components of a project without Storybook, captured where they live.

An element is a route of the user's own dev server and a CSS selector. The first
element the selector matches is shot on its own (clipped to its box) and the render
checks read only that element and what is inside it; its controls are focused and
hovered in turn. Runs, baseline and last job live in their own space under
.ipaud/lab/elements/. Tab order and keyboard traps need the whole page: capture the
page for those.
"""

from __future__ import annotations

from pathlib import Path

import visual
from visual import CaptureError

SPACE = "elements"
MAX_SELECTOR = 200


def parse(body: dict) -> list[dict]:
    """[{route, selector}] from the request, routes checked like page routes."""
    items = body.get("elements")
    if not isinstance(items, list) or not 1 <= len(items) <= visual.MAX_ROUTES:
        raise CaptureError(f"give 1-{visual.MAX_ROUTES} elements, each a route and a CSS selector")
    out = []
    for it in items:
        route = it.get("route") if isinstance(it, dict) else None
        sel = it.get("selector") if isinstance(it, dict) else None
        sel = sel.strip() if isinstance(sel, str) else ""
        # The selector only ever reaches document.querySelector and Playwright's css= engine.
        if not sel or len(sel) > MAX_SELECTOR or not sel.isprintable():
            raise CaptureError(f"selector: 1-{MAX_SELECTOR} printable characters, for {str(route)[:40]!r}")
        out.append({"route": route, "selector": sel})
    visual.check_target({"base_url": body.get("base_url"), "routes": [e["route"] for e in out]})
    return [dict(t) for t in dict.fromkeys(tuple(e.items()) for e in out)]


def saved(job: dict | None) -> list[dict]:
    """The elements of the last capture, re-checked; [] when there are none or they are odd."""
    try:
        return parse({**(job or {}), "elements": (job or {}).get("elements")})
    except CaptureError:
        return []


def capture(project: Path, body: dict, playwright_dir: str | None, node: str | None) -> dict:
    elements = parse(body)
    job = {**body, "routes": list(dict.fromkeys(e["route"] for e in elements))}
    return visual.capture(project, job, playwright_dir, node, space=SPACE, elements=elements)
