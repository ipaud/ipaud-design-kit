#!/usr/bin/env python3
"""IPAUD Design Lab: a local page for a project's design evidence.

    python3 lab/server.py <project> [--port N] [--scan-mode auto|akos|standalone] [--akos-home DIR]
                          [--playwright-dir DIR] [--node BIN]

Audit Viewer (scan.py JSON, AKOS review history), Tokens Studio (CSS custom
properties, tokens.css and DESIGN.md exports, Style Comparator), Visual
(screenshots of the user's local dev server, render checks, diffs against an
approved baseline) and Motion (motion inventory, reduced-motion comparison);
the Audit view ties those rendered checks to static findings (evidence.json).
Browser work uses the user's own Playwright; it is never installed. Binds
127.0.0.1 only, makes no network calls, reads the project, writes working files
under .ipaud/lab/ and project files only as an export the user previewed and
confirmed. AKOS stays the engine: the Lab never scores.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import secrets
import subprocess
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LAB = Path(__file__).resolve().parent
KIT = LAB.parent
sys.path.insert(0, str(LAB))
sys.path.insert(0, str(KIT / "scripts"))
import compare  # noqa: E402
import evidence  # noqa: E402
import motion  # noqa: E402
import tokens as tk  # noqa: E402
import visual  # noqa: E402
import components  # noqa: E402
import elements  # noqa: E402
from standalone import parse_registry  # noqa: E402

STATIC = {"/app.js": ("app.js", "text/javascript"), "/app.css": ("app.css", "text/css")}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
MAX_BODY = 4 * 1024 * 1024
MAX_REPORT = 1024 * 1024
SCAN_TIMEOUT = 600
SPACE_OF = {"visual": "", "components": "components", "elements": "elements"}  # URL segment -> capture space
REVIEW_FILES = ("report.md", "report.json", "metadata.json")
STAGING = ".tmp-review-"


def profiles() -> list[dict]:
    out = []
    for f in sorted((KIT / "profiles").glob("*.md")):
        parts = f.read_text().split("---\n")
        p = parse_registry(parts[1]) if len(parts) > 2 and parts[0] == "" else {}
        if p.get("id"):  # validate.py enforces the schema; skip anything else
            out.append({k: p.get(k) for k in ("id", "name", "best_for", "axes")})
    return out


def _no_nan(constant):
    raise ValueError(f"{constant} is not valid JSON")


# --- AKOS review history (read-only, same layout and skip rules as akos history)

def _review_dirs(project: Path) -> list[Path]:
    base = project / ".akos" / "reviews"
    if base.is_symlink() or not base.is_dir() or project.resolve() not in base.resolve().parents:
        return []
    return sorted((d for d in base.iterdir()
                   if not d.name.startswith((".", STAGING)) and d.is_dir() and not d.is_symlink()),
                  key=lambda d: d.name, reverse=True)


def _load_review(d: Path) -> tuple[dict, dict]:
    for name in REVIEW_FILES:
        f = d / name
        if f.is_symlink() or not f.is_file():
            raise ValueError(f"missing {name}")
    try:
        meta, report = (json.loads((d / n).read_text(), parse_constant=_no_nan)
                        for n in ("metadata.json", "report.json"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"unreadable: {exc}") from None
    if not isinstance(meta, dict) or not isinstance(report, dict):
        raise ValueError("metadata.json and report.json must hold JSON objects")
    if not isinstance(report.get("scores", {}), dict):
        raise ValueError("scores must be an object")
    return meta, report


def list_reviews(project: Path) -> list[dict]:
    out = []
    for d in _review_dirs(project):
        try:
            meta, report = _load_review(d)
        except ValueError as exc:
            out.append({"id": d.name, "corrupt": str(exc)})
            continue
        out.append({"id": d.name, **{k: meta.get(k) for k in ("type", "timestamp", "profile", "branch", "commit")},
                    "decision": report.get("decision"), "scores": report.get("scores") or {}})
    return out


def read_review(project: Path, review_id: str) -> dict | None:
    d = next((d for d in _review_dirs(project) if d.name == review_id), None)
    if d is None:
        return None
    meta, report = _load_review(d)
    text = (d / "report.md").read_bytes()[:MAX_REPORT].decode("utf-8", "replace")
    return {"id": review_id, "metadata": meta, "report": report, "markdown": text}


# --- server -------------------------------------------------------------------

class Lab:
    def __init__(self, project: Path, scan_mode: str = "auto", akos_home: str | None = None,
                 playwright_dir: str | None = None, node: str | None = None):
        self.project = project.resolve()
        self.scan_mode = scan_mode
        self.akos_home = akos_home
        self.playwright_dir = playwright_dir
        self.node = node
        self.token = secrets.token_urlsafe(32)
        self.scan_lock = threading.Lock()
        self.capture_lock = threading.Lock()
        self.fetches = threading.BoundedSemaphore(2)  # story-index loads at once

    def visual(self, space: str = "") -> dict:
        job = visual.saved_job(self.project, space)
        extra = components.saved_form(job) if space == components.SPACE else {}
        if job and "storybook" in job:  # only the re-checked options leave the server
            job = {**job, "storybook": {"globals": extra.get("globals"), "states": extra.get("states", [])}}
        if job and space == elements.SPACE:
            job = {**job, "elements": elements.saved(job)}
        return {**visual.status(self.project, self.playwright_dir, self.node),
                "job": job, "runs": visual.list_runs(self.project, space),
                "baseline": visual.baseline(self.project, space), **extra}

    def _exclusive(self, fn, *args):
        # Capture and approve both write .ipaud/lab: one at a time.
        if not self.capture_lock.acquire(blocking=False):
            raise visual.CaptureError("a capture or approval is already running")
        try:
            return fn(*args)
        finally:
            self.capture_lock.release()

    def capture(self, body: dict) -> dict:
        return self._exclusive(visual.capture, self.project, body, self.playwright_dir, self.node)

    def approve(self, run_id: str, space: str = "") -> dict:
        return self._exclusive(visual.approve, self.project, run_id, space)

    def capture_stories(self, body: dict) -> dict:
        return self._exclusive(components.capture, self.project, body, self.playwright_dir, self.node)

    def capture_elements(self, body: dict) -> dict:
        return self._exclusive(elements.capture, self.project, body, self.playwright_dir, self.node)

    def motion_render(self, body: dict) -> dict:
        return self._exclusive(motion.render, self.project, body, self.playwright_dir, self.node)

    def compare(self, body: dict) -> dict:
        return self._exclusive(compare.run, self.project, body, self.playwright_dir, self.node)

    def evidence(self, body: dict) -> dict:
        run_id, story_run_id = body.get("run_id"), body.get("story_run_id")
        if not all(r is None or isinstance(r, str) for r in (run_id, story_run_id)):
            raise evidence.EvidenceError("run_id and story_run_id must be strings")
        return self._exclusive(evidence.attach, self.project, body.get("scan"), run_id, True, story_run_id)

    def scan(self) -> dict:
        cmd = [sys.executable, str(KIT / "scripts" / "scan.py"), str(self.project),
               "--mode", self.scan_mode, "--format", "json"]
        if self.akos_home:
            cmd += ["--akos-home", self.akos_home]
        with self.scan_lock:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=SCAN_TIMEOUT)
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            return {"ok": False, "exit_code": proc.returncode, "error": proc.stderr.strip()[-2000:] or "no output"}
        return {"ok": True, "exit_code": proc.returncode, "note": proc.stderr.strip()[-500:], "result": result}

    def export(self, body: dict, write: bool) -> dict:
        tokens = tk.validate(body.get("tokens"))
        dark_style = tk.check_dark_style(body.get("dark_style") or ".dark")
        if body.get("target") in ("css", "tailwind"):
            css = body["target"] == "css"
            default, suffix, header = ("tokens.css", ".css", tk.CSS_HEADER) if css else \
                ("tailwind.tokens.cjs", ".cjs", tk.TW_HEADER)
            target = tk.resolve_target(self.project, body.get("path") or default, suffix)
            existing = tk.read_existing(target)
            if existing is not None and not existing.startswith(header):
                raise tk.ExportError(f"{target.name} was not written by the Lab; export to a new file instead")
            content = (tk.render_css if css else tk.render_tailwind)(tokens, dark_style)
        elif body.get("target") == "design-md":
            target = tk.resolve_target(self.project, "DESIGN.md", ".md")
            profile = body.get("profile") or None
            if profile is not None and profile not in {p["id"] for p in profiles()}:
                raise tk.ExportError(f"unknown design profile: {str(profile)[:40]}")
            existing = tk.read_existing(target)
            content = tk.merge_design_md(existing, tokens, profile)
        else:
            raise tk.ExportError("target must be 'css', 'tailwind' or 'design-md'")
        rel = target.relative_to(self.project).as_posix()
        if write:
            if body.get("confirm") is not True:
                raise tk.ExportError("confirm must be true")
            return {"written": rel, "sha256": tk.write(target, content, body.get("base_sha256"))}
        current = existing or ""
        diff = "".join(difflib.unified_diff(current.splitlines(True), content.splitlines(True),
                                            f"a/{rel}", f"b/{rel}"))
        return {"path": rel, "exists": target.is_file(), "base_sha256": tk.sha256(target),
                "diff": diff or "(no change)", "content": content}


class Handler(BaseHTTPRequestHandler):
    server_version = "IPAUDLab"
    sys_version = ""

    @property
    def lab(self) -> Lab:
        return self.server.lab

    def log_message(self, fmt, *args):  # quiet: the terminal shows the URL only
        pass

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        for k, v in HEADERS.items():
            self.send_header(k, v)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _png(self, img: Path | None) -> None:
        if img is None:
            return self._json(404, {"error": "no such image"})
        return self._send(200, img.read_bytes(), "image/png")

    def _host_ok(self) -> bool:
        # DNS rebinding: a page on another name that resolves to 127.0.0.1 must
        # not reach the API.
        port = self.server.server_address[1]
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"error": "bad host"})
        path = self.path.split("?", 1)[0]
        try:
            if path == "/":
                html = (LAB / "web" / "index.html").read_text().replace("__LAB_TOKEN__", self.lab.token)
                return self._send(200, html.encode(), "text/html; charset=utf-8")
            if path in STATIC:
                name, ctype = STATIC[path]
                return self._send(200, (LAB / "web" / name).read_bytes(), f"{ctype}; charset=utf-8")
            if path == "/api/info":
                return self._json(200, {"project": str(self.lab.project), "scan_mode": self.lab.scan_mode,
                                        "kit_version": json.loads((KIT / ".claude-plugin/plugin.json")
                                                                  .read_text())["version"],
                                        "profiles": profiles()})
            if path == "/api/history":
                return self._json(200, {"reviews": list_reviews(self.lab.project)})
            m = re.fullmatch(r"/api/history/([A-Za-z0-9_.-]{1,200})", path)
            if m:
                review = read_review(self.lab.project, m.group(1))
                return self._json(200, review) if review else self._json(404, {"error": "no such review"})
            if path == "/api/tokens":
                return self._json(200, tk.extract(self.lab.project))
            # /api/visual/... is the pages space, /api/components/... the Storybook one,
            # /api/elements/... elements of pages.
            m = re.fullmatch(r"/api/(visual|components|elements)", path)
            if m:
                return self._json(200, self.lab.visual(SPACE_OF[m.group(1)]))
            m = re.fullmatch(r"/api/(visual|components|elements)/runs/([A-Za-z0-9-]{1,40})", path)
            if m:
                run = visual.read_run(self.lab.project, m.group(2), SPACE_OF[m.group(1)])
                return self._json(200, run) if run else self._json(404, {"error": "no such run"})
            m = re.fullmatch(r"/api/(visual|components|elements)/image/([A-Za-z0-9-]{1,40})/(shots|diff)/([A-Za-z0-9_.-]{1,120})", path)
            if m:
                return self._png(visual.image_path(self.lab.project, *m.group(2, 3, 4), SPACE_OF[m.group(1)]))
            if path == "/api/motion":
                return self._json(200, {**motion.inventory(self.lab.project),
                                        "rendered": motion.last_render(self.lab.project)})
            if path == "/api/compare":
                return self._json(200, {"latest": compare.latest(self.lab.project)})
            m = re.fullmatch(r"/api/compare/image/([A-Za-z0-9-]{1,40})/(a|b|diff)/([A-Za-z0-9_.-]{1,120})", path)
            if m:
                return self._png(compare.image_path(self.lab.project, *m.groups()))
        except visual.CaptureError as exc:
            return self._json(404, {"error": str(exc)})
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            return self._json(500, {"error": str(exc)})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        # Writes and scans need the per-run token in a custom header: a
        # cross-site form or fetch cannot send it without a preflight we never
        # answer.
        if not self._host_ok():
            return self._json(403, {"error": "bad host"})
        if not secrets.compare_digest(self.headers.get("X-Lab-Token", ""), self.lab.token):
            return self._json(403, {"error": "missing or wrong lab token"})
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self._json(415, {"error": "send application/json"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            return self._json(413, {"error": "body too large"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
        except ValueError as exc:
            return self._json(400, {"error": f"bad JSON: {exc}"})
        try:
            if self.path == "/api/scan":
                return self._json(200, self.lab.scan())
            if self.path == "/api/export/preview":
                return self._json(200, self.lab.export(body, write=False))
            if self.path == "/api/export":
                return self._json(200, self.lab.export(body, write=True))
            if self.path == "/api/visual/capture":
                return self._json(200, self.lab.capture(body))
            if self.path == "/api/components/stories":
                if not self.lab.fetches.acquire(blocking=False):
                    return self._json(429, {"error": "a story index is already loading"})
                try:
                    return self._json(200, components.stories(body))
                finally:
                    self.lab.fetches.release()
            if self.path == "/api/components/capture":
                return self._json(200, self.lab.capture_stories(body))
            if self.path == "/api/elements/capture":
                return self._json(200, self.lab.capture_elements(body))
            m = re.fullmatch(r"/api/(visual|components|elements)/approve", self.path)
            if m:
                if body.get("confirm") is not True:
                    raise visual.CaptureError("confirm must be true")
                return self._json(200, self.lab.approve(str(body.get("run_id", "")), SPACE_OF[m.group(1)]))
            if self.path == "/api/motion/render":
                return self._json(200, self.lab.motion_render(body))
            if self.path == "/api/compare":
                return self._json(200, self.lab.compare(body))
            if self.path == "/api/evidence":
                return self._json(200, self.lab.evidence(body))
        except visual.CaptureError as exc:
            return self._json(400, {"error": str(exc)})
        except evidence.EvidenceError as exc:
            return self._json(400, {"error": str(exc)})
        except tk.StaleExport as exc:
            return self._json(409, {"error": str(exc)})
        except tk.ExportError as exc:
            return self._json(400, {"error": str(exc)})
        except subprocess.TimeoutExpired:
            return self._json(504, {"error": f"scan took longer than {SCAN_TIMEOUT}s"})
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            return self._json(500, {"error": str(exc)})
        return self._json(404, {"error": "not found"})


def make_server(lab: Lab, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.lab = lab
    return server


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", type=Path)
    ap.add_argument("--port", type=int, default=0, help="default: a free port")
    ap.add_argument("--scan-mode", choices=["auto", "akos", "standalone"], default="auto")
    ap.add_argument("--akos-home")
    ap.add_argument("--playwright-dir", help="folder whose node_modules has playwright (default: the project or a parent)")
    ap.add_argument("--node", help="Node.js binary for capture (default: node on PATH)")
    a = ap.parse_args(argv)
    if not a.project.is_dir():
        ap.error(f"not a directory: {a.project}")
    server = make_server(Lab(a.project, a.scan_mode, a.akos_home, a.playwright_dir, a.node), a.port)
    print(f"IPAUD Design Lab: http://127.0.0.1:{server.server_address[1]}/  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
