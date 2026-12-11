#!/usr/bin/env python3
"""Design Lab rendered evidence: what the rendered page says about each static finding.

    python3 lab/evidence.py <project> --scan scan.json [--run RUN_ID] [--no-write]

Joins a scan (scan.py --format json, standalone or akos mode) with the render
checks of a Visual run of pages, a Visual run of Storybook stories and the last
Motion comparison. Each finding of a rule with a render check gets one status:

  matched         the check failed and either a failing element's id or class
                  appears in the finding's source, or the failing story renders
                  the finding's component (Button.tsx and Button.stories.tsx).
                  matched_by names the tie: a name match, not proof that this
                  line caused it
  reproduced      the check failed on the tested routes; no failing element
                  could be tied to this finding
  not_reproduced  the check passed on every tested route and viewport; the
                  finding may sit on a route or state that was not rendered
  untested        no render check for the rule, or no run that ran it

It never changes a severity, a level or a score: AKOS (or the reviewer) decides.
The result is written to <project>/.ipaud/lab/evidence.json, for a review to cite.
Its inputs are unsigned local files: the evidence is as trustworthy as the
project folder.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import components  # noqa: E402
import motion  # noqa: E402
import visual  # noqa: E402

SCHEMA = "ipaud-lab-evidence/1"
# Also an AKOS external evidence file (docs/contracts/external-evidence.md in AKOS):
# `akos rules run --evidence` reads source, findings[].rule_id/path/line/status/reason/stale.
AKOS_EVIDENCE_CONTRACT = 1
SOURCE = "ipaud-design-kit lab"
AKOS_MAX_BYTES = 9 * 1024 * 1024  # AKOS refuses a whole evidence file over 10 MB
RENDER_CHECKS = {
    "DK_FIXED_WIDTH_OVERFLOW": "overflow",
    "DK_TINY_TEXT": "tiny-text",
    "DK_FOCUS_OUTLINE_REMOVED": "focus-visible",  # and focus-contrast (indicator against what is behind it)
    "DK_MOTION_NO_REDUCED_MOTION": "reduced-motion",
    "DK_TRANSITION_ALL": "transition-all",
    "DK_GRADIENT_TEXT": "gradient-text",
    "DK_GLASS_NO_FALLBACK": "glass-contrast",
    "DK_RADIUS_SCALE_DRIFT": "radius-scale",
    "DK_SHADOW_SCALE_DRIFT": "shadow-scale",
}
MAX_FINDINGS = 10000
MAX_SOURCE_BYTES = 2 * 1024 * 1024
CONTEXT_LINES = 6  # lines above the finding read for its selector (a CSS rule's head)
MAX_MATCHES = 5
# Read-side caps: run.json and motion.json are local files a project could plant.
MAX_CHECKS = 500
MAX_TARGETS = 50
MAX_NAMES = 12
MAX_TOKEN = 100
MAX_TOKENS = 2000
MAX_SPAN_LINES = 200
MAX_CONTEXT = 20_000  # characters per evidence entry
MAX_CACHE_BYTES = 50 * 1024 * 1024
MAX_TEXT = 200  # echoed strings (routes, reasons)
BUDGET_S = 30
STATUSES = ("matched", "reproduced", "not_reproduced", "untested")
WORD = re.compile(r"[\w-]+(?:\[[^\]\s]{0,100}\])?")
PROVENANCE = "unsigned local files under .ipaud/lab/: as trustworthy as the project folder"
NOTE = ("Rendered evidence for static findings. It never changes severity, level or scores. "
        "'matched' ties a failing element (by id or class name) or a failing story (by component file name) "
        "to the finding, a heuristic: read matched_by. "
        "'not_reproduced' means the tested routes did not show it, not that the finding is wrong.")
# Names too common to tie an element to one finding.
GENERIC = {"flex", "grid", "block", "inline", "inline-block", "inline-flex", "hidden", "relative", "absolute", "fixed",
           "sticky", "static", "container", "row", "col", "items-center", "items-start", "items-end", "justify-center",
           "justify-between", "justify-start", "justify-end", "mx-auto", "truncate", "sr-only", "group", "peer", "dark",
           "light", "active", "disabled", "clearfix", "wrapper", "content", "inner", "outer", "main"}
# Tailwind utilities with a scale value (p-4, text-sm, w-full); arbitrary values (w-[520px]) stay specific.
UTILITY = re.compile(r"-?(?:[pm][trblxyse]?|gap(?:-[xy])?|space-[xy]|w|h|size|min-w|max-w|min-h|max-h|top|left|right"
                     r"|bottom|inset(?:-[xy])?|z|order|basis|text|font|leading|tracking|bg|border(?:-[trblxy])?|rounded"
                     r"(?:-[trbl]{1,2})?|shadow|opacity|gap|col-span|row-span)-[\w./]+")


class EvidenceError(ValueError):
    """Bad scan input: refuse, write nothing."""


def _tokens(target) -> list[str]:
    if not isinstance(target, dict):
        return []
    classes = target.get("classes") if isinstance(target.get("classes"), list) else []
    names = [target.get("id")] + classes[:MAX_NAMES]
    return [n for n in names if isinstance(n, str) and 0 < len(n) <= MAX_TOKEN
            and n not in GENERIC and not UTILITY.fullmatch(n)]


def _run_time(run_id: str) -> float | None:
    try:
        return datetime.strptime(run_id[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _clean_findings(scan) -> tuple[list[dict], int]:
    if not isinstance(scan, dict) or not isinstance(scan.get("findings"), list):
        raise EvidenceError("scan must be scan.py JSON with a findings list")
    if len(scan["findings"]) > MAX_FINDINGS:
        raise EvidenceError(f"at most {MAX_FINDINGS} findings")
    out = []
    for f in scan["findings"]:
        ev = f.get("evidence") if isinstance(f, dict) else None
        # AKOS refuses a whole evidence file over one bad entry: keep only well-formed locations.
        ev = [e for e in ev if isinstance(e, dict) and isinstance(e.get("path"), str) and e["path"]
              and type(e.get("line_start")) is int and e["line_start"] >= 1] if isinstance(ev, list) else []
        if not isinstance(f, dict) or not isinstance(f.get("rule_id"), str) or not ev:
            continue
        out.append({**f, "evidence": ev})
    return out, len(scan["findings"]) - len(out)


class Sources:
    """Reads each project file once, only inside the project."""

    def __init__(self, project: Path):
        self.root = project.resolve()
        self.cache: dict[Path, tuple[list[str], float] | None] = {}
        self.cached_bytes = 0

    def resolve(self, path: str) -> Path | None:
        try:
            p = Path(path)
            p = (p if p.is_absolute() else self.root / p).resolve()
        except (OSError, ValueError):  # NUL, lone surrogates, loops
            return None
        return p if self.root in p.parents else None

    def get(self, p: Path) -> tuple[list[str], float] | None:
        if p not in self.cache:
            try:
                st = p.stat()
                ok = p.is_file() and st.st_size <= MAX_SOURCE_BYTES and self.cached_bytes + st.st_size <= MAX_CACHE_BYTES
                self.cache[p] = (p.read_text(errors="replace").split("\n"), st.st_mtime) if ok else None
                self.cached_bytes += st.st_size if ok else 0
            except (OSError, ValueError):
                self.cache[p] = None
        return self.cache[p]

    def rel(self, raw: str) -> str:
        """Project-relative path, the key AKOS matches on; the raw path if outside."""
        p = self.resolve(raw)
        return p.relative_to(self.root).as_posix() if p else raw

    def context(self, f: dict) -> tuple[str, float | None, str]:
        """Source text around the finding (falls back to the snippets), its
        file's mtime, and the project-relative path."""
        parts, mtime, rel = [], None, f["evidence"][0]["path"]
        for e in f["evidence"][:5]:
            parts.append(str(e.get("snippet") or "")[:2000])
            p = self.resolve(e["path"])
            src = self.get(p) if p else None
            if p and e is f["evidence"][0]:
                rel = p.relative_to(self.root).as_posix()
            if src:
                lines, mtime = src
                start = e.get("line_start") if isinstance(e.get("line_start"), int) else 1
                end = e.get("line_end") if isinstance(e.get("line_end"), int) else start
                end = min(max(start, end), start + MAX_SPAN_LINES)
                parts.append("\n".join(lines[max(0, start - 1 - CONTEXT_LINES): end])[:MAX_CONTEXT])
        return "\n".join(parts), mtime, rel


def _viewport(v) -> int | None:
    return v if type(v) is int and 0 < v <= 10_000 else None


def _run_checks(by_rule: dict[str, list[dict]], run: dict | None, stories: bool) -> None:
    if not isinstance(run, dict):
        return
    checks = run.get("checks")
    meta = run.get("stories") if stories and isinstance(run.get("stories"), dict) else {}
    names: dict[str, str] = {}  # one component name per story, however many checks it has
    for c in (checks if isinstance(checks, list) else [])[:MAX_CHECKS]:
        if not isinstance(c, dict) or not isinstance(c.get("rule_id"), str) or c["rule_id"] not in by_rule \
                or c.get("status") not in ("fail", "pass"):
            continue
        targets = c.get("targets") if isinstance(c.get("targets"), list) else []
        item = {"source": f"{'story' if stories else 'visual'} run {_text(run.get('id'))}", "check": _text(c.get("check")),
                "route": _text(c.get("route")), "viewport": _viewport(c.get("viewport")), "theme": _text(c.get("theme")),
                "status": c["status"], "targets": targets[:MAX_TARGETS]}
        if stories:
            m = components.ROUTE.fullmatch(c.get("route")) if isinstance(c.get("route"), str) else None
            if not m:
                continue
            sid = m.group(1)
            if sid not in names:
                names[sid] = components.story_component(meta.get(sid))
            label = f"story {sid}" + (f" with {m.group(2).replace('+', ' ')}" if m.group(2) else "")
            item.update(route=_text(label), story=sid, component=names[sid])
        by_rule[c["rule_id"]].append(item)


def _checks(run: dict | None, motion_rec: dict | None, story_run: dict | None = None) -> dict[str, list[dict]]:
    """Rendered checks per rule (pages, then stories); the motion comparison counts
    as a reduced-motion check."""
    by_rule: dict[str, list[dict]] = {r: [] for r in RENDER_CHECKS}
    _run_checks(by_rule, run, stories=False)
    _run_checks(by_rule, story_run, stories=True)
    routes = (motion_rec or {}).get("routes")
    job = (motion_rec or {}).get("job")
    for page in (routes if isinstance(routes, list) else [])[:MAX_CHECKS]:
        if not isinstance(page, dict) or page.get("error") or not isinstance(page.get("elements"), list):
            continue
        loops = [e for e in page["elements"] if isinstance(e, dict) and e.get("effect") == "loops"]
        by_rule["DK_MOTION_NO_REDUCED_MOTION"].append({
            "source": f"motion comparison {_text(motion_rec.get('at'))}", "check": "motion-render",
            "route": _text(page.get("route")), "viewport": _viewport(job.get("viewport")) if isinstance(job, dict) else None,
            "theme": "reduced-motion", "status": "fail" if loops else "pass",
            "targets": [e["normal"].get("target") for e in loops if isinstance(e.get("normal"), dict)][:MAX_TARGETS]})
    return by_rule


def _text(v) -> str:
    return str(v)[:MAX_TEXT] if v is not None else ""


def _token_index(failing: list[dict]) -> dict[str, list[tuple[str, tuple[str, ...], dict]]]:
    """First word of each failing token -> (token, its words, the check).
    A token like md:w-[520px] needs every word (md, w-[520px]) in the text."""
    index, seen = defaultdict(list), set()
    for c in failing:
        for t in c["targets"]:
            for token in _tokens(t):
                words = tuple(WORD.findall(token))
                if token in seen or not words or len(seen) >= MAX_TOKENS:
                    continue
                seen.add(token)
                index[words[0]].append((token, words, c))
    return index


def _matches(text: str, index: dict) -> list[dict]:
    """O(len(text)): the text is split into words once and looked up."""
    words = set(WORD.findall(text))
    found = []
    for w in words:
        for token, parts, c in index.get(w, ()):
            if all(p in words for p in parts):
                found.append({"token": token, "check": c["check"], "route": c["route"], "viewport": c["viewport"],
                              "theme": c["theme"], "source": c["source"]})
                if len(found) >= MAX_MATCHES:
                    return sorted(found, key=lambda m: m["token"])
    return sorted(found, key=lambda m: m["token"])


def _story_matches(path: str, failing: list[dict]) -> list[dict]:
    """Failing stories of the component this file belongs to (Button.tsx -> Button.stories.tsx)."""
    name = components.component_name(path)
    found, seen = [], set()
    for c in failing:
        if name and c.get("component") == name and c["story"] not in seen:
            seen.add(c["story"])
            found.append({"story": c["story"], "via": f"component name '{name}'", "check": c["check"],
                          "route": c["route"], "viewport": c["viewport"], "theme": c["theme"], "source": c["source"]})
            if len(found) >= MAX_MATCHES:
                break
    return found


def build(project: Path, scan: dict, run: dict | None, motion_rec: dict | None, story_run: dict | None = None) -> dict:
    findings, dropped = _clean_findings(scan)
    by_rule = _checks(run, motion_rec, story_run)
    rules = {}
    for rule, checks in by_rule.items():
        status = "untested" if not checks else "reproduced" if any(c["status"] == "fail" for c in checks) else "not_reproduced"
        # Named after the checks that ran (focus-visible and focus-contrast share a rule).
        names = sorted({c["check"] for c in checks if c["check"]})
        rules[rule] = {"check": "/".join(names) or RENDER_CHECKS[rule], "status": status, "tested": len(checks),
                       "failed": sum(c["status"] == "fail" for c in checks),
                       "routes": sorted({c["route"] for c in checks})[:20]}
    sources = Sources(project)
    # A file changed after the oldest run that fed the checks is stale.
    times = [t for t in (_run_time(r["id"]) for r in (run, story_run) if r and isinstance(r.get("id"), str)) if t]
    run_at = min(times) if times else None
    indexes = {r: _token_index([c for c in cs if c["status"] == "fail"]) for r, cs in by_rule.items()}
    failing_stories = {r: [c for c in cs if c["status"] == "fail" and c.get("story")] for r, cs in by_rule.items()}
    deadline = time.monotonic() + BUDGET_S
    out = []
    for f in findings:
        if time.monotonic() > deadline:
            ev = f["evidence"][0]
            out.append({"rule_id": f["rule_id"], "path": sources.rel(ev["path"]), "line": ev.get("line_start"),
                        "matched_by": [], "stale": False, "status": "untested", "reason": "evidence time budget reached"})
            continue
        text, mtime, rel = sources.context(f)
        ev = f["evidence"][0]
        entry = {"rule_id": f["rule_id"], "severity": f.get("severity"), "level": f.get("level"),
                 "confidence": f.get("confidence"), "path": rel, "line": ev.get("line_start"), "matched_by": [],
                 "stale": bool(run_at and mtime and mtime > run_at)}
        rule = rules.get(f["rule_id"])
        if rule is None:
            entry.update(status="untested", reason="no render check for this rule")
        elif rule["status"] == "untested":
            entry.update(status="untested", reason=f"no run with the {rule['check']} check")
        elif rule["status"] == "not_reproduced":
            entry.update(status="not_reproduced", reason=_text(f"{rule['check']} passed on {', '.join(rule['routes'])}"))
        else:
            by_story = _story_matches(rel, failing_stories[f["rule_id"]])
            entry["matched_by"] = (by_story + _matches(text, indexes[f["rule_id"]]))[:MAX_MATCHES]
            failing = "/".join(sorted({c["check"] for c in by_rule[f["rule_id"]] if c["status"] == "fail"}))
            reason = f"{failing} failed {rule['failed']} of {rule['tested']} times"
            if by_story:
                reason += f", in story {', '.join(m['story'] for m in by_story[:3])} of this component"
            entry.update(status="matched" if entry["matched_by"] else "reproduced", reason=_text(reason))
        out.append(entry)
    counts = {s: sum(e["status"] == s for e in out) for s in STATUSES}
    record = {"schema": SCHEMA, "akos_evidence_contract": AKOS_EVIDENCE_CONTRACT, "source": SOURCE, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "note": NOTE, "provenance": PROVENANCE, "scan": {"mode": scan.get("mode"), "status": scan.get("status"), "findings": len(findings),
                                   "skipped_malformed": dropped},
            "sources": {"visual_run": run["id"] if run else None, "visual_status": _text((run or {}).get("status")),
                        "base_url": _text(((run or {}).get("job") or {}).get("base_url")) if isinstance((run or {}).get("job"), dict) else "",
                        "motion_at": _text((motion_rec or {}).get("at")),
                        "story_run": story_run["id"] if story_run else None,
                        "story_status": _text((story_run or {}).get("status")),
                        "storybook_url": _text(story_run["job"].get("base_url"))
                        if story_run and isinstance(story_run.get("job"), dict) else ""},
            "counts": counts, "rules": rules, "findings": out}
    if len(json.dumps(record)) > AKOS_MAX_BYTES:
        # Keep it readable by AKOS: the name matches are the bulky, Lab-only part.
        record = {**record, "matched_by_dropped": True, "findings": [{**e, "matched_by": []} for e in out]}
    return record


def pick_run(project: Path, run_id: str | None, space: str = "") -> dict | None:
    """The named run, else the newest one that rendered (ok or partial)."""
    if run_id:
        run = visual.read_run(project, run_id, space)
        if run is None:
            raise EvidenceError(f"no such {'story ' if space else ''}run: {run_id[:40]}")
        return run
    for r in visual.list_runs(project, space):
        if r.get("status") in ("ok", "partial"):
            return visual.read_run(project, r["id"], space)
    return None


def attach(project: Path, scan: dict, run_id: str | None = None, write: bool = True,
           story_run_id: str | None = None) -> dict:
    try:
        story_run = pick_run(project, story_run_id, components.SPACE)
    except visual.CaptureError:
        if story_run_id:
            raise
        story_run = None  # an unreadable story space must not hide the page and motion evidence
    record = build(project, scan, pick_run(project, run_id), motion.last_render(project), story_run)
    if write:
        visual.write_json(visual._ensure_lab_dir(project) / "evidence.json", record)
    return record


def load(project: Path) -> dict | None:
    f = visual.lab_dir(project) / "evidence.json"
    try:
        data = json.loads(f.read_text()) if f.is_file() and not f.is_symlink() else None
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and data.get("schema") == SCHEMA else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", type=Path)
    ap.add_argument("--scan", required=True, help="scan.py JSON file, or - for stdin")
    ap.add_argument("--run", help="Visual run id (default: the newest that rendered)")
    ap.add_argument("--story-run", help="Visual run id of Storybook stories (default: the newest that rendered)")
    ap.add_argument("--no-write", action="store_true", help="print only; do not write .ipaud/lab/evidence.json")
    a = ap.parse_args(argv)
    try:
        scan = json.load(sys.stdin) if a.scan == "-" else json.loads(Path(a.scan).read_text())
        record = attach(a.project, scan, a.run, write=not a.no_write, story_run_id=a.story_run)
    except (OSError, ValueError) as exc:
        print(f"evidence: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(record, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
