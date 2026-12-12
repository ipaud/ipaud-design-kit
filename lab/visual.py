"""Design Lab visual capture: validate a capture job, find the user's own
Playwright, run lab/capture.mjs, keep runs and the approved baseline under
<project>/.ipaud/lab/ (gitignored by its own .gitignore).

Nothing is installed. Without Node or Playwright the Lab reports "visual
verification pending" and how to add Playwright to the project.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

LAB = Path(__file__).resolve().parent
CAPTURE = LAB / "capture.mjs"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
VIEWPORT_RANGE = (320, 2560)
MAX_ROUTES = 30
MAX_VIEWPORTS = 6
THEMES = ("light", "dark")
KEEP_RUNS = 10
CAPTURE_TIMEOUT = 900
RUN_ID = re.compile(r"\d{8}T\d{9}Z-[0-9a-f]{8}")  # UTC to the millisecond: sorts by time
SHOT_NAME = re.compile(r"[A-Za-z0-9-]{1,90}__\d{3,4}__(?:light|dark)(?:__(?:focus|hover))?\.png")
INSTALL_HINT = ("Visual verification pending: no Playwright found. In the project run "
                "`npm i -D playwright` and `npx playwright install chromium`, then reload. The Lab never installs it.")


class CaptureError(ValueError):
    """Bad capture request or a capture that could not run."""


def lab_dir(project: Path) -> Path:
    return project / ".ipaud" / "lab"


# Separate runs, baseline and last job per space: "" for pages (the Visual tab),
# "components" for Storybook stories, "elements" for elements of pages, so approving
# one never replaces another.
SPACES = ("", "components", "elements")


def space_dir(project: Path, space: str = "") -> Path:
    if space not in SPACES:
        raise CaptureError(f"unknown capture space: {str(space)[:20]!r}")
    if not space:
        return lab_dir(project)
    d = lab_dir(project) / space
    if d.is_symlink():
        raise CaptureError(f".ipaud/lab/{space} is a link; refusing to read or write through it")
    if d.exists() and not d.is_dir():
        raise CaptureError(f".ipaud/lab/{space} is not a folder")
    return d


def _ensure_space(project: Path, space: str = "") -> Path:
    root = _ensure_lab_dir(project)
    d = space_dir(project, space)
    if d != root:
        d.mkdir(exist_ok=True)
    return d


def _ensure_lab_dir(project: Path) -> Path:
    root = project / ".ipaud"
    for d in (root, lab_dir(project)):
        if d.is_symlink():
            raise CaptureError(f"{d} is a link; refusing to write through it")
    lab_dir(project).mkdir(parents=True, exist_ok=True)
    ignore = root / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# IPAUD Design Lab working files: screenshots, diffs, baseline.\n*\n")
    return lab_dir(project)


def find_playwright(project: Path, explicit: str | None = None) -> Path | None:
    """The folder from which `require("playwright")` resolves: --playwright-dir,
    else the project or a parent (monorepo root), as Node would find it."""
    if explicit:
        d = Path(explicit).expanduser().resolve()
        return d if (d / "node_modules" / "playwright" / "package.json").is_file() else None
    for d in [project.resolve(), *project.resolve().parents]:
        if (d / "node_modules" / "playwright" / "package.json").is_file():
            return d
    return None


def status(project: Path, playwright_dir: str | None, node: str | None) -> dict:
    found = find_playwright(project, playwright_dir)
    node_bin = node or shutil.which("node")
    ok = bool(found and node_bin)
    return {"available": ok, "playwright_from": str(found) if found else None, "node": node_bin,
            "hint": None if ok else INSTALL_HINT if node_bin else "Visual verification pending: Node.js not found."}


def check_target(body: dict, max_routes: int = MAX_ROUTES) -> tuple[str, list[str]]:
    """base_url on the user's own machine and routes that stay on it."""
    base = body.get("base_url")
    parts = urlsplit(base) if isinstance(base, str) else None
    if not parts or parts.scheme not in ("http", "https") or parts.hostname not in LOCAL_HOSTS:
        raise CaptureError("base_url must be http(s)://localhost, 127.0.0.1 or [::1] (your own dev server)")
    if parts.username or parts.password:
        raise CaptureError("base_url must not carry credentials")
    # urlsplit drops tabs and newlines silently; a query or fragment would swallow the routes.
    if len(base) > 200 or any(c in base for c in "?#\\ ") or any(ord(c) < 32 or ord(c) == 127 for c in base):
        raise CaptureError("base_url is scheme, host, port and an optional path: no spaces, '?', '#' or '\\'")
    routes = body.get("routes")
    if not isinstance(routes, list) or not 1 <= len(routes) <= max_routes:
        raise CaptureError(f"give 1-{max_routes} routes")
    for r in routes:
        # Control characters are stripped by URL parsers: "/\t/evil" becomes "//evil".
        if not isinstance(r, str) or not r.startswith("/") or r.startswith("//") or len(r) > 300 \
                or "\\" in r or any(ord(c) < 32 or ord(c) == 127 for c in r):
            raise CaptureError(f"route must be a path starting with '/': {str(r)[:40]!r}")
    return base, list(dict.fromkeys(routes))


def is_viewport(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and VIEWPORT_RANGE[0] <= v <= VIEWPORT_RANGE[1]


def validate_job(body: dict) -> dict:
    base, routes = check_target(body)
    viewports = body.get("viewports")
    if not isinstance(viewports, list) or not 1 <= len(viewports) <= MAX_VIEWPORTS \
            or not all(is_viewport(v) for v in viewports):
        raise CaptureError(f"viewports: 1-{MAX_VIEWPORTS} widths between {VIEWPORT_RANGE[0]} and {VIEWPORT_RANGE[1]}")
    themes = body.get("themes")
    if not isinstance(themes, list) or not themes or not all(isinstance(t, str) for t in themes) \
            or not set(themes) <= set(THEMES):
        raise CaptureError("themes: light and/or dark")
    return {"base_url": base, "routes": routes, "viewports": sorted(set(viewports)),
            "themes": [t for t in THEMES if t in themes]}


def saved_job(project: Path, space: str = "") -> dict | None:
    f = space_dir(project, space) / "capture.json"
    try:
        raw = json.loads(f.read_text()) if f.is_file() and not f.is_symlink() else None
        if raw is None:
            return None
        job = validate_job(raw)
        if space and isinstance(raw.get("storybook"), dict):
            job["storybook"] = raw["storybook"]  # story options, re-checked by components.saved_form
        if space == "elements" and "elements" in raw:
            job["elements"] = raw["elements"]  # re-checked by elements.saved
        return job
    except (OSError, ValueError, RecursionError):
        return None


def run_dirs(parent: Path) -> list[Path]:
    """Run folders under parent, newest first; links and stray names skipped."""
    if parent.is_symlink() or not parent.is_dir():
        return []
    return sorted((d for d in parent.iterdir() if RUN_ID.fullmatch(d.name) and d.is_dir() and not d.is_symlink()),
                  key=lambda d: d.name, reverse=True)


def _run_dirs(project: Path, space: str = "") -> list[Path]:
    return run_dirs(space_dir(project, space) / "runs")


def new_run_id() -> str:
    now = time.time()
    return f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime(now))}{int(now * 1000) % 1000:03d}Z-{secrets.token_hex(4)}"


def write_json(path: Path, data) -> None:
    """Write a Lab file through a temp file and a rename, so a link, FIFO or
    device planted in its place is replaced, never followed or blocked on."""
    if path.is_symlink():
        raise CaptureError(f"{path.name} is a link; refusing to write through it")
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def subdir(project: Path, name: str) -> Path:
    """.ipaud/lab/<name>, created, never a link."""
    d = _ensure_lab_dir(project) / name
    if d.is_symlink():
        raise CaptureError(f".ipaud/lab/{name} is a link; refusing to write through it")
    d.mkdir(exist_ok=True)
    return d


def require_playwright(project: Path, playwright_dir: str | None, node: str | None) -> dict:
    st = status(project, playwright_dir, node)
    if not st["available"]:
        raise CaptureError(st["hint"])
    return st


def run_node(project: Path, st: dict, payload: dict) -> tuple[dict | None, str | None]:
    """Run capture.mjs with a JSON job; (result, None) or (None, error)."""
    try:
        proc = subprocess.run([st["node"], str(CAPTURE)], input=json.dumps({**payload, "playwright_from": st["playwright_from"]}),
                              capture_output=True, text=True, timeout=CAPTURE_TIMEOUT, cwd=str(project))
        if proc.returncode == 0:
            result = json.loads(proc.stdout)
            if isinstance(result, dict):
                return result, None
            return None, "capture printed no JSON object"
        return None, (proc.stderr.strip().splitlines() or ["capture failed"])[-1][:500]
    except subprocess.TimeoutExpired:
        return None, f"capture took longer than {CAPTURE_TIMEOUT}s"
    except ValueError:
        return None, "capture printed no JSON"


def prune(parent: Path, keep: int) -> None:
    # ponytail: keeps the newest `keep` runs; the baseline is a separate copy.
    for d in run_dirs(parent)[keep:]:
        shutil.rmtree(d)


def list_runs(project: Path, space: str = "") -> list[dict]:
    out = []
    for d in _run_dirs(project, space):
        try:
            r = _load_run(d)
            out.append({"id": d.name, "status": r.get("status"), "job": r.get("job"),
                        "shots": len(r["shots"]),
                        "failed_checks": sum(isinstance(c, dict) and c.get("status") == "fail" for c in r.get("checks", [])),
                        "changed": sum(isinstance(x, dict) and x.get("status") in ("changed", "size-changed")
                                       for x in r.get("diffs", []))})
        except CaptureError:
            out.append({"id": d.name, "status": "corrupt"})
    return out


def _load_run(d: Path) -> dict:
    """run.json as checked data; CaptureError if missing or malformed (e.g. the
    Lab was stopped mid-capture)."""
    try:
        run = json.loads((d / "run.json").read_text())
    except (OSError, ValueError, RecursionError):
        raise CaptureError(f"run {d.name} has no readable run.json") from None
    if not isinstance(run, dict) or not all(isinstance(run.get(k, []), list) for k in ("shots", "checks", "diffs")):
        raise CaptureError(f"run {d.name} has a malformed run.json")
    run["shots"] = [s for s in run.get("shots", []) if isinstance(s, dict) and isinstance(s.get("name"), str)]
    return run


def read_run(project: Path, run_id: str, space: str = "") -> dict | None:
    d = next((d for d in _run_dirs(project, space) if d.name == run_id), None)
    if d is None:
        return None
    return {**_load_run(d), "id": run_id}


def baseline(project: Path, space: str = "") -> dict | None:
    f = space_dir(project, space) / "baseline" / "baseline.json"
    try:
        return json.loads(f.read_text()) if f.is_file() and not f.is_symlink() else None
    except (OSError, ValueError, RecursionError):
        return None


def image_path(project: Path, source: str, kind: str, name: str, space: str = "") -> Path | None:
    """Only names this module writes, inside .ipaud/lab; anything else is None."""
    if not SHOT_NAME.fullmatch(name):
        return None
    root = space_dir(project, space)
    if source == "baseline" and kind == "shots":
        p = root / "baseline" / name
    elif kind in ("shots", "diff"):
        d = next((d for d in _run_dirs(project, space) if d.name == source), None)
        p = d / kind / name if d and not (d / kind).is_symlink() else None
    else:
        return None
    return p if p and p.is_file() and not p.is_symlink() else None


def capture(project: Path, body: dict, playwright_dir: str | None, node: str | None,
            space: str = "", storybook: dict | None = None, run_meta: dict | None = None,
            elements: list[dict] | None = None) -> dict:
    """storybook: story options (theme global, states) when capturing Storybook stories;
    elements: [{route, selector}] when capturing elements of pages (elements.parse)."""
    job = validate_job(body)
    if storybook is not None:
        job["storybook"] = storybook
    if elements is not None:
        job["elements"] = elements
    st = require_playwright(project, playwright_dir, node)
    root = _ensure_space(project, space)
    runs = root / "runs"
    if runs.is_symlink():
        raise CaptureError("runs is a link; refusing to write through it")
    runs.mkdir(exist_ok=True)
    write_json(root / "capture.json", job)
    run_id = new_run_id()
    out = runs / run_id
    out.mkdir()
    base = root / "baseline"
    result, error = run_node(project, st, {**job, "mode": "capture", "out_dir": str(out),
                                           "storybook": storybook if storybook is not None else False,
                                           "baseline_dir": str(base) if (base / "baseline.json").is_file() else None})
    record = {"job": job, "status": "error" if error else "ok", "error": error, **(result or {}), **(run_meta or {})}
    if result and any(isinstance(s, dict) and s.get("status") == "error" for s in result.get("shots", [])):
        record["status"] = "partial"
    write_json(out / "run.json", record)
    prune(runs, KEEP_RUNS)
    return {"id": run_id, **record}


def approve(project: Path, run_id: str, space: str = "") -> dict:
    """Replace the baseline with a run's screenshots: stage a full copy, then
    swap directories, so a failure never leaves a half baseline."""
    d = next((d for d in _run_dirs(project, space) if d.name == run_id), None)
    if d is None:
        raise CaptureError("no such run")
    run = _load_run(d)
    shots = [s["name"] for s in run["shots"] if s.get("status") == "ok" and SHOT_NAME.fullmatch(s["name"])
             and (d / "shots" / s["name"]).is_file()]
    if not shots:
        raise CaptureError("this run has no screenshots to approve")
    root = _ensure_space(project, space)
    stage = root / f".baseline-{secrets.token_hex(4)}"
    stage.mkdir()
    try:
        for name in shots:
            shutil.copy2(d / "shots" / name, stage / name)
        info = {"run_id": run_id, "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "shots": shots, "job": run.get("job")}
        write_json(stage / "baseline.json", info)
        old = root / "baseline"
        trash = root / f".old-baseline-{secrets.token_hex(4)}"
        if old.exists():
            os.replace(old, trash)
        os.replace(stage, old)
        shutil.rmtree(trash, ignore_errors=True)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return info
