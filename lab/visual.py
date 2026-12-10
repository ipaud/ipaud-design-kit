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
SHOT_NAME = re.compile(r"[A-Za-z0-9-]{1,90}__\d{3,4}__(?:light|dark)\.png")
INSTALL_HINT = ("Visual verification pending: no Playwright found. In the project run "
                "`npm i -D playwright` and `npx playwright install chromium`, then reload. The Lab never installs it.")


class CaptureError(ValueError):
    """Bad capture request or a capture that could not run."""


def lab_dir(project: Path) -> Path:
    return project / ".ipaud" / "lab"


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


def validate_job(body: dict) -> dict:
    base = body.get("base_url")
    parts = urlsplit(base) if isinstance(base, str) else None
    if not parts or parts.scheme not in ("http", "https") or parts.hostname not in LOCAL_HOSTS:
        raise CaptureError("base_url must be http(s)://localhost, 127.0.0.1 or [::1] (your own dev server)")
    if parts.username or parts.password:
        raise CaptureError("base_url must not carry credentials")
    routes = body.get("routes")
    if not isinstance(routes, list) or not 1 <= len(routes) <= MAX_ROUTES:
        raise CaptureError(f"give 1-{MAX_ROUTES} routes")
    for r in routes:
        # Control characters are stripped by URL parsers: "/\t/evil" becomes "//evil".
        if not isinstance(r, str) or not r.startswith("/") or r.startswith("//") or len(r) > 300 \
                or "\\" in r or any(ord(c) < 32 or ord(c) == 127 for c in r):
            raise CaptureError(f"route must be a path starting with '/': {str(r)[:40]!r}")
    viewports = body.get("viewports")
    if not isinstance(viewports, list) or not 1 <= len(viewports) <= MAX_VIEWPORTS or not all(
            isinstance(v, int) and not isinstance(v, bool) and VIEWPORT_RANGE[0] <= v <= VIEWPORT_RANGE[1]
            for v in viewports):
        raise CaptureError(f"viewports: 1-{MAX_VIEWPORTS} widths between {VIEWPORT_RANGE[0]} and {VIEWPORT_RANGE[1]}")
    themes = body.get("themes")
    if not isinstance(themes, list) or not themes or not all(isinstance(t, str) for t in themes) \
            or not set(themes) <= set(THEMES):
        raise CaptureError("themes: light and/or dark")
    return {"base_url": base, "routes": list(dict.fromkeys(routes)), "viewports": sorted(set(viewports)),
            "themes": [t for t in THEMES if t in themes]}


def saved_job(project: Path) -> dict | None:
    f = lab_dir(project) / "capture.json"
    try:
        return validate_job(json.loads(f.read_text())) if f.is_file() and not f.is_symlink() else None
    except (OSError, ValueError):
        return None


def _run_dirs(project: Path) -> list[Path]:
    runs = lab_dir(project) / "runs"
    if runs.is_symlink() or not runs.is_dir():
        return []
    return sorted((d for d in runs.iterdir() if RUN_ID.fullmatch(d.name) and d.is_dir() and not d.is_symlink()),
                  key=lambda d: d.name, reverse=True)


def list_runs(project: Path) -> list[dict]:
    out = []
    for d in _run_dirs(project):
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
    except (OSError, ValueError):
        raise CaptureError(f"run {d.name} has no readable run.json") from None
    if not isinstance(run, dict) or not all(isinstance(run.get(k, []), list) for k in ("shots", "checks", "diffs")):
        raise CaptureError(f"run {d.name} has a malformed run.json")
    run["shots"] = [s for s in run.get("shots", []) if isinstance(s, dict) and isinstance(s.get("name"), str)]
    return run


def read_run(project: Path, run_id: str) -> dict | None:
    d = next((d for d in _run_dirs(project) if d.name == run_id), None)
    if d is None:
        return None
    return {"id": run_id, **_load_run(d)}


def baseline(project: Path) -> dict | None:
    f = lab_dir(project) / "baseline" / "baseline.json"
    try:
        return json.loads(f.read_text()) if f.is_file() and not f.is_symlink() else None
    except (OSError, ValueError):
        return None


def image_path(project: Path, source: str, kind: str, name: str) -> Path | None:
    """Only names this module writes, inside .ipaud/lab; anything else is None."""
    if not SHOT_NAME.fullmatch(name):
        return None
    if source == "baseline" and kind == "shots":
        p = lab_dir(project) / "baseline" / name
    elif kind in ("shots", "diff"):
        d = next((d for d in _run_dirs(project) if d.name == source), None)
        p = d / kind / name if d else None
    else:
        return None
    return p if p and p.is_file() and not p.is_symlink() else None


def capture(project: Path, body: dict, playwright_dir: str | None, node: str | None) -> dict:
    job = validate_job(body)
    st = status(project, playwright_dir, node)
    if not st["available"]:
        raise CaptureError(st["hint"])
    root = _ensure_lab_dir(project)
    if (root / "runs").is_symlink():
        raise CaptureError(".ipaud/lab/runs is a link; refusing to write through it")
    (root / "capture.json").write_text(json.dumps(job, indent=2))
    now = time.time()
    run_id = f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime(now))}{int(now * 1000) % 1000:03d}Z-{secrets.token_hex(4)}"
    out = root / "runs" / run_id
    out.mkdir(parents=True)
    base = root / "baseline"
    payload = {**job, "playwright_from": st["playwright_from"], "out_dir": str(out),
               "baseline_dir": str(base) if (base / "baseline.json").is_file() else None}
    try:
        proc = subprocess.run([st["node"], str(CAPTURE)], input=json.dumps(payload), capture_output=True, text=True,
                              timeout=CAPTURE_TIMEOUT, cwd=str(project))
        result = json.loads(proc.stdout) if proc.returncode == 0 else None
        error = None if result is not None else (proc.stderr.strip().splitlines() or ["capture failed"])[-1][:500]
    except subprocess.TimeoutExpired:
        result, error = None, f"capture took longer than {CAPTURE_TIMEOUT}s"
    except ValueError:
        result, error = None, "capture printed no JSON"
    record = {"job": job, "status": "error" if error else "ok", "error": error, **(result or {})}
    if result and any(s.get("status") == "error" for s in result.get("shots", [])):
        record["status"] = "partial"
    (out / "run.json").write_text(json.dumps(record, indent=2))
    _prune(project)
    return {"id": run_id, **record}


def _prune(project: Path) -> None:
    # ponytail: keeps the newest KEEP_RUNS runs; the baseline is a separate copy.
    for d in _run_dirs(project)[KEEP_RUNS:]:
        shutil.rmtree(d)


def approve(project: Path, run_id: str) -> dict:
    """Replace the baseline with a run's screenshots: stage a full copy, then
    swap directories, so a failure never leaves a half baseline."""
    d = next((d for d in _run_dirs(project) if d.name == run_id), None)
    if d is None:
        raise CaptureError("no such run")
    run = _load_run(d)
    shots = [s["name"] for s in run["shots"] if s.get("status") == "ok" and SHOT_NAME.fullmatch(s["name"])
             and (d / "shots" / s["name"]).is_file()]
    if not shots:
        raise CaptureError("this run has no screenshots to approve")
    root = _ensure_lab_dir(project)
    stage = root / f".baseline-{secrets.token_hex(4)}"
    stage.mkdir()
    try:
        for name in shots:
            shutil.copy2(d / "shots" / name, stage / name)
        info = {"run_id": run_id, "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "shots": shots, "job": run.get("job")}
        (stage / "baseline.json").write_text(json.dumps(info, indent=2))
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
