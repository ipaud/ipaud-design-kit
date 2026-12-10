"""Design Lab Motion: what moves in a project, for how long and on which curve.

Static: animation and transition declarations and @keyframes in stylesheets,
Tailwind motion classes in markup, each with its durations, easings, whether it
loops and whether it is reduced-motion handling. Facts, not verdicts: the DK_
rules judge.

Rendered: capture.mjs (mode "motion") reads each element's computed motion on
the user's dev server twice, without and with reduced motion emulated; join()
says what reduced motion does to it.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from pathlib import Path

import tokens as tk  # also puts rules/design and scripts on sys.path
import visual
import _dk_text  # noqa: E402
from standalone import collect  # noqa: E402

MARKUP_GLOBS = ["**/*.html", "**/*.jsx", "**/*.tsx", "**/*.vue", "**/*.svelte", "**/*.astro"]
MAX_ITEMS = 2000
MAX_ROUTES = 10
RENDER_LIMIT = 300  # elements per route and mode
OFF_MS = 10  # reduced-motion resets often use 0.01ms: this short counts as off

DECL = re.compile(r"(?<![\w-])(animation|transition)(?:-(duration|timing-function|iteration-count|delay|name|property))?\s*:")
KEYFRAMES = re.compile(r"@(?:-webkit-)?keyframes\s+([\w-]+)")
TIME = re.compile(r"(?<![\w.-])(\d*\.?\d+)(ms|s)(?![\w-])")
EASING = re.compile(r"cubic-bezier\([^)]{0,100}\)|steps\([^)]{0,40}\)|linear\([^)]{0,200}\)"
                    r"|(?<![\w-])(?:ease-in-out|ease-in|ease-out|ease|linear|step-start|step-end)(?![\w-])")
KEYFRAMES_BLOCK = re.compile(r"keyframes")
REDUCED_BLOCK = re.compile(r"prefers-reduced-motion")
BUDGET_S = 20  # wall-clock cap for one inventory; past it the list is cut and marked
GUARD = re.compile(r"prefers-reduced-motion|motion-reduce:|motion-safe:|useReducedMotion|reducedMotion")
KEYWORDS = {"linear": (0, 0, 1, 1), "ease": (0.25, 0.1, 0.25, 1), "ease-in": (0.42, 0, 1, 1),
            "ease-out": (0, 0, 0.58, 1), "ease-in-out": (0.42, 0, 0.58, 1)}

# Tailwind: classes in markup. Built-in animate-spin/ping/pulse/bounce loop forever.
TW = re.compile(r"(?<![^\s\"'`{])((?:[\w-]+:)*)(animate-(?:\[[^\]\s]+\]|[\w-]+)|transition(?:-(?:all|colors|opacity|shadow|transform))?"
                r"|duration-(?:\d+|\[[^\]\s]+\])|ease-(?:linear|in-out|in|out|\[[^\]\s]+\]))(?![\w-])")
TW_ANIMATIONS = {"animate-spin": (1000.0, "linear"), "animate-ping": (1000.0, "cubic-bezier(0, 0, 0.2, 1)"),
                 "animate-pulse": (2000.0, "cubic-bezier(0.4, 0, 0.6, 1)"), "animate-bounce": (1000.0, None)}
TW_EASE = {"ease-linear": "linear", "ease-in": "cubic-bezier(0.4, 0, 1, 1)", "ease-out": "cubic-bezier(0, 0, 0.2, 1)",
           "ease-in-out": "cubic-bezier(0.4, 0, 0.2, 1)"}
TW_DEFAULT = (150.0, "cubic-bezier(0.4, 0, 0.2, 1)")  # transition-* without duration-/ease-


def curve(easing: str) -> dict | None:
    """Control points of a CSS easing, for drawing; None when it cannot be drawn
    as one curve (linear() with stops, invalid values)."""
    e = " ".join(easing.lower().split())
    if e in KEYWORDS:
        return {"type": "bezier", "points": list(KEYWORDS[e])}
    if e in ("step-start", "step-end"):
        return {"type": "steps", "count": 1, "position": e[5:]}
    m = re.fullmatch(r"cubic-bezier\(([^)]*)\)", e)
    if m:
        try:
            pts = [float(x) for x in m.group(1).split(",")]
        except ValueError:
            return None
        ok = len(pts) == 4 and 0 <= pts[0] <= 1 and 0 <= pts[2] <= 1 and all(abs(p) < 100 for p in pts)
        return {"type": "bezier", "points": pts} if ok else None
    m = re.fullmatch(r"steps\(\s*(\d{1,4})\s*(?:,\s*(jump-start|jump-end|jump-none|jump-both|start|end))?\s*\)", e)
    if m and int(m.group(1)) > (1 if m.group(2) == "jump-none" else 0):
        return {"type": "steps", "count": int(m.group(1)), "position": m.group(2) or "end"}
    return None


def _ms(number: str, unit: str) -> float:
    return float(number) * (1000 if unit == "s" else 1)


def _split(value: str) -> list[str]:
    """Top-level comma parts: `opacity .2s, transform cubic-bezier(0,0,1,1) .3s`."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(value):
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            parts.append(value[start:i])
            start = i + 1
    return [p.strip() for p in parts + [value[start:]] if p.strip()]


def describe(longhand: str | None, value: str) -> dict:
    """Durations, easings and looping of one declaration value. Shorthands
    follow CSS defaults: no time means 0s, no easing means `ease`."""
    durations, easings = [], []
    for part in _split(value):
        times = [_ms(n, u) for n, u in TIME.findall(part)]
        easing = EASING.search(part)
        if longhand is None:
            durations.append(times[0] if times else 0.0)
            easings.append(easing.group(0) if easing else "ease")
        elif longhand == "duration":
            durations += times
        elif longhand == "timing-function" and easing:
            easings.append(easing.group(0))
    return {"durations_ms": durations, "easings": [" ".join(e.split()) for e in easings],
            "infinite": bool(re.search(r"(?<![\w-])infinite(?![\w-])", value))}


def _css_items(path: Path, rel: str) -> list[dict]:
    masked = tk._mask(path)
    index = tk.TextIndex(masked)
    items = []
    for m in KEYFRAMES.finditer(masked):
        items.append({"path": rel, "line": index.line(m.start()), "kind": "keyframes",
                      "selector": "", "property": "@keyframes", "value": m.group(1), "durations_ms": [],
                      "easings": [], "infinite": False, "reduced_motion": None})
    for m in DECL.finditer(masked):
        if index.inside(m.start(), KEYFRAMES_BLOCK):
            continue
        end = tk.value_end(masked, m.end(), 500)
        value = " ".join(masked[m.end():end if end >= 0 else m.end() + 200].split())[:200]
        if not value or value in ("none", "initial", "inherit", "unset"):
            continue
        selector = " ".join(index.selector(m.start()).split())[:120]
        reduced = "block" if index.inside(m.start(), REDUCED_BLOCK) else None
        items.append({"path": rel, "line": index.line(m.start()), "kind": m.group(1),
                      "selector": selector, "property": m.group(0).rstrip(": "), "value": value,
                      **describe(m.group(2), value), "reduced_motion": reduced})
    return items


def _tw_duration(cls: str) -> float | None:
    """duration-300 -> 300; duration-[0.4s] -> 400; anything else None."""
    if not cls.startswith("duration-"):
        return None
    v = cls[9:]
    if v.isdigit():
        return float(v)
    m = TIME.fullmatch(v[1:-1]) if v.startswith("[") else None
    return _ms(*m.groups()) if m else None


def _class_items(path: Path, rel: str) -> list[dict]:
    _, masked = _dk_text.read(path)
    items = []
    for n, line in enumerate(masked.split("\n"), 1):
        found = TW.findall(line)
        names = [c for _, c in found]
        # A bare "transition" may be prose; count it only on a line with a class list.
        if not found or (set(names) == {"transition"} and not re.search(r"class(?:Name)?\s*[=:]", line)):
            continue
        variants = "".join(v for v, _ in found)
        durations = [d for d in map(_tw_duration, names) if d is not None]
        easings = [TW_EASE.get(c) or c[6:-1].replace("_", " ") for c in names if c.startswith("ease-")]
        if any(c.startswith("transition") for c in names):
            durations = durations or [TW_DEFAULT[0]]
            easings = easings or [TW_DEFAULT[1]]
        loops = False
        for c in names:
            if c in TW_ANIMATIONS:
                ms, easing = TW_ANIMATIONS[c]
                durations, easings, loops = durations + [ms], easings + [easing] * bool(easing), True
            elif c.startswith("animate-["):
                d = describe(None, c[9:-1][:200].replace("_", " "))
                durations, easings, loops = durations + d["durations_ms"], easings + d["easings"], loops or d["infinite"]
        items.append({"path": rel, "line": n, "kind": "class", "selector": "",
                      "property": "class", "value": " ".join(v + c for v, c in found)[:200],
                      "durations_ms": durations, "easings": easings,
                      "infinite": loops,
                      "reduced_motion": "variant" if ("motion-reduce:" in variants or "motion-safe:" in variants) else None})
    return items


def inventory(project: Path) -> dict:
    """Every motion declaration and class in the project, plus a summary."""
    items, guard, truncated = [], False, False
    css = collect(project, tk.CSS_GLOBS, {})
    markup = collect(project, MARKUP_GLOBS, {})
    deadline = time.monotonic() + BUDGET_S
    for path, reader in [*((p, _css_items) for p in css), *((p, _class_items) for p in markup)]:
        if len(items) > MAX_ITEMS or time.monotonic() > deadline:
            truncated = True
            break
        rel = path.relative_to(project).as_posix()
        items += reader(path, rel)
        guard = guard or bool(GUARD.search(_dk_text.read(path)[1]))
    truncated = truncated or len(items) > MAX_ITEMS
    items = items[:MAX_ITEMS]
    return {"items": items, "summary": summarize(items, guard), "truncated": truncated,
            "files_read": len(css) + len(markup)}


def summarize(items: list[dict], guard: bool) -> dict:
    moving = [i for i in items if i["kind"] != "keyframes" and i["reduced_motion"] != "block"]
    durations = Counter(d for i in moving for d in i["durations_ms"] if d > 0)
    easings = Counter(e for i in moving for e in i["easings"])
    return {
        "animations": sum(i["kind"] == "animation" for i in moving),
        "transitions": sum(i["kind"] == "transition" for i in moving),
        "classes": sum(i["kind"] == "class" for i in moving),
        "keyframes": sum(i["kind"] == "keyframes" for i in items),
        "loops": sum(i["infinite"] for i in moving),
        "reduced_motion_rules": sum(i["reduced_motion"] == "block" for i in items),
        "reduced_motion_guard": guard,
        "durations": [{"ms": ms, "count": n} for ms, n in sorted(durations.items())],
        "easings": [{"value": e, "count": n, "curve": curve(e)} for e, n in easings.most_common()],
    }


# --- rendered: computed motion with and without reduced motion ---------------

def _total(e: dict | None) -> float:
    if not e:
        return 0.0
    return max((e.get("animation") or {}).get("duration_ms") or 0, (e.get("transition") or {}).get("duration_ms") or 0)


def join(normal: list[dict], reduce: list[dict]) -> list[dict]:
    """Per element: what reduced motion does. `loops` when an infinite animation
    still runs, `unchanged`, `reduced` (shorter, or stops looping) or `stops`."""
    by_key = {e.get("key"): e for e in reduce if isinstance(e, dict)}
    out = []
    for e in normal:
        if not isinstance(e, dict):
            continue
        r = by_key.get(e.get("key"))
        before, after = _total(e), _total(r)
        if r and r.get("loops"):
            effect = "loops"
        elif not r or (after <= OFF_MS and not r.get("running")):
            effect = "stops"
        elif after < before or (e.get("loops") and not r.get("loops")):
            effect = "reduced"
        else:
            effect = "unchanged"
        out.append({"selector": e.get("selector"), "normal": e, "reduce": r, "effect": effect})
    order = ["loops", "unchanged", "reduced", "stops"]
    return sorted(out, key=lambda x: order.index(x["effect"]))


def render(project: Path, body: dict, playwright_dir: str | None, node: str | None) -> dict:
    base, routes = visual.check_target(body, MAX_ROUTES)
    viewport = body.get("viewport", 1440)
    if not visual.is_viewport(viewport):
        raise visual.CaptureError("viewport: one width between 320 and 2560")
    st = visual.require_playwright(project, playwright_dir, node)
    root = visual._ensure_lab_dir(project)
    job = {"base_url": base, "routes": routes, "viewport": viewport}
    result, error = visual.run_node(project, st, {**job, "mode": "motion", "limit": RENDER_LIMIT})
    pages = []
    for r in (result or {}).get("routes", []):
        if isinstance(r, dict):
            pages.append({"route": r.get("route"), "error": r.get("error"),
                          "elements": join(r.get("normal") or [], r.get("reduce") or [])})
    status = "error" if error else "partial" if any(p["error"] for p in pages) else "ok"
    record = {"job": job, "status": status, "error": error, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "routes": pages, "blocked_requests": (result or {}).get("blocked_requests", 0)}
    visual.write_json(root / "motion.json", record)
    return record


def last_render(project: Path) -> dict | None:
    f = visual.lab_dir(project) / "motion.json"
    try:
        data = json.loads(f.read_text()) if f.is_file() and not f.is_symlink() else None
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("routes"), list) else None
