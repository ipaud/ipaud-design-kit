#!/usr/bin/env python3
"""Standalone runner for the Kit's rules, for machines without AKOS.

A compatible subset of AKOS's rule runner, not a second engine: same registry
files, same detector contract (run(files) -> findings with evidence), same
`akos:allow RULE_ID` suppression window, same exit codes and JSON shape. It has
no reasoning profiles, no scoring and no review history; with AKOS installed,
scan.py hands the scan to AKOS instead (see docs/integration-contract.md).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
from pathlib import Path, PurePosixPath

KIT = Path(__file__).resolve().parents[1]
# Same pruning and budgets as AKOS's runner, so both modes see the same files.
IGNORE_DIRS = {"node_modules", ".git", "dist", "build", "vendor", ".next", "__pycache__", ".venv"}
MAX_FILES = 10_000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 100 * 1024 * 1024
SUPPRESS_RE = re.compile(r"akos:allow\s+([A-Z0-9_]+)")
SUPPRESS_WINDOW = 5
COMMENT_PREFIXES = ("#", "//", "--", "/*", "*", "<!--")
JS_SUFFIXES = {".cjs", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".vue", ".svelte"}
SEVERITIES = {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
CONFIDENCES = {"Certain", "High", "Moderate", "Low"}
LEVELS = {"A", "B"}
STATUSES = {"stable", "draft", "deprecated"}
ID_PREFIX = "DK_"


class RegistryError(ValueError):
    pass


# --- registry: the YAML subset the Kit's registries are written in -----------

def _scalar(value: str):
    value = value.strip()
    if " #" in value and not value.startswith(("[", '"')):
        raise RegistryError("inline comments are not supported; put the comment on its own line")
    if value.startswith(("[", '"')):
        return json.loads(value)
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    return {"true": True, "false": False}.get(value, value)


def parse_registry(text: str) -> dict:
    """Two levels: `key: scalar`, `key:` + indented `sub: scalar` or `- item`.
    Flow lists must be JSON. Anything else is an error, never a guess."""
    data: dict = {}
    parent = None
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()
        try:
            if indent == 0:
                key, sep, value = line.partition(":")
                if not sep:
                    raise RegistryError("expected `key:`")
                parent = None if value.strip() else key
                data[key] = _scalar(value) if value.strip() else None
            elif parent and indent == 2 and line.startswith("- "):
                data[parent] = (data[parent] or []) + [_scalar(line[2:])]
            elif parent and indent == 2:
                key, sep, value = line.partition(":")
                if not sep or not value.strip():
                    raise RegistryError("nested maps deeper than one level are not supported")
                data[parent] = {**(data[parent] or {}), key: _scalar(value)}
            else:
                raise RegistryError("unexpected indentation")
        except (json.JSONDecodeError, RegistryError) as exc:
            raise RegistryError(f"line {n}: {exc}") from exc
    return data


def _check(rule: dict, name: str) -> None:
    """The enum checks AKOS's rule_schema makes, so a typo fails here too
    instead of silently dropping or mis-ranking a rule."""
    problems = []
    if not str(rule["id"]).startswith(ID_PREFIX):
        problems.append(f"id must start with {ID_PREFIX}")
    if rule["level"] not in LEVELS:
        problems.append("level must be A or B")
    if rule["status"] not in STATUSES:
        problems.append(f"status must be one of {sorted(STATUSES)}")
    if rule["confidence"] not in CONFIDENCES:
        problems.append(f"confidence must be one of {sorted(CONFIDENCES)}")
    if not isinstance(rule["severity"], dict) or rule["severity"].get("default") not in SEVERITIES:
        problems.append(f"severity.default must be one of {sorted(SEVERITIES)}")
    if rule["level"] == "B" and rule["severity"].get("default") in {"CRITICAL", "HIGH"}:
        problems.append("Level B is capped at MEDIUM")
    if not isinstance(rule["applies_to"], dict) or rule["applies_to"].get("target") != "project-source":
        problems.append("applies_to.target must be project-source")
    if problems:
        raise RegistryError(f"{name}: " + "; ".join(problems))


def load_rules(root: Path = KIT) -> list[dict]:
    rules = []
    for yaml_path in sorted((root / "rules").glob("*/*.yaml")):
        rule = parse_registry(yaml_path.read_text(encoding="utf-8"))
        missing = {"id", "title", "domain", "level", "severity", "confidence", "detector",
                   "applies_to", "recommendation", "status"} - set(rule)
        if missing:
            raise RegistryError(f"{yaml_path.name}: missing {sorted(missing)}")
        _check(rule, yaml_path.name)
        if rule["status"] == "stable":
            rules.append(rule)
    return rules


# --- files --------------------------------------------------------------------

def collect(target: Path, globs: list[str], seen: dict | None = None) -> list[Path]:
    """Files under target matching any glob. Ignored and symlinked directories
    are pruned and symlinked files skipped, as in AKOS. An oversize file or too
    many files is an error: a partial scan must not read as clean."""
    patterns = [g.replace("**/", "") for g in globs]
    files = []
    for folder, dirs, names in os.walk(target, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS and not (Path(folder) / d).is_symlink())
        for name in sorted(names):
            path = Path(folder) / name
            rel = PurePosixPath(path.relative_to(target).as_posix())
            # is_file() also skips FIFOs and devices, which would block a read.
            if path.is_symlink() or not path.is_file() or not any(rel.match(p) for p in patterns):
                continue
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                raise OSError(f"{path}: larger than {MAX_FILE_BYTES} bytes")
            if seen is not None and path not in seen:
                seen[path] = size
                seen[None] = seen.get(None, 0) + size  # running total, each file counted once
                if seen[None] > MAX_TOTAL_BYTES:
                    raise OSError(f"matching files exceed {MAX_TOTAL_BYTES} bytes in total")
            files.append(path)
            if len(files) > MAX_FILES:
                raise OSError(f"more than {MAX_FILES} matching files under {target}")
    return files


# --- suppression (same directive and window as AKOS) -------------------------

def _in_comment(path: Path, line: str, start: int) -> bool:
    prefix = line[:start]
    if prefix.lstrip().startswith(COMMENT_PREFIXES):
        return True
    # ponytail: AKOS lexes JS-family files; a comment opener earlier on the line
    # is the approximation here. AKOS mode is authoritative.
    return path.suffix.lower() in JS_SUFFIXES and ("//" in prefix or "/*" in prefix)


def is_suppressed(finding: dict, rule_id: str, cache: dict) -> bool:
    for ev in finding["evidence"]:
        path = Path(ev["path"])
        if path not in cache:
            cache[path] = path.read_text(encoding="utf-8", errors="replace").splitlines()
        lines = cache[path]
        last = ev["line_start"]
        for line in lines[max(0, last - SUPPRESS_WINDOW): last]:
            for m in SUPPRESS_RE.finditer(line):
                if m.group(1) == rule_id and _in_comment(path, line, m.start()):
                    return True
    return False


# --- run ------------------------------------------------------------------------

def _load_detector(rule: dict, root: Path):
    path = (root / rule["detector"]).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("detector resolves outside the Kit")
    spec = importlib.util.spec_from_file_location(f"dk_rule_{rule['id']}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _checked(raw) -> list[dict]:
    if not isinstance(raw, list):
        raise TypeError("run() must return a list")
    for f in raw:
        ev = f.get("evidence") if isinstance(f, dict) else None
        if not ev or not all(isinstance(e, dict) and {"path", "line_start"} <= set(e) for e in ev):
            raise TypeError("each finding needs evidence with path and line_start")
        if f.get("severity_override", "LOW") not in SEVERITIES:
            raise TypeError("unknown severity_override")
        if f.get("confidence_override", "Low") not in CONFIDENCES:
            raise TypeError("unknown confidence_override")
    return raw


def _finding(rule: dict, f: dict) -> dict:
    severity = f.get("severity_override", rule["severity"]["default"])
    return {
        "rule_id": rule["id"], "title": rule["title"], "domain": rule["domain"],
        "level": rule["level"], "severity": severity,
        "confidence": f.get("confidence_override", rule["confidence"]),
        "evidence": f["evidence"], "recommendation": f.get("detail", rule["recommendation"]),
        "blocking": bool(f.get("blocking")) or severity == "CRITICAL",
    }


def scan(target: Path, root: Path = KIT) -> dict:
    errors: list[dict] = []
    try:
        rules = load_rules(root)
    except (OSError, RegistryError) as exc:
        rules, errors = [], [{"phase": "discovery", "rule_id": None, "path": None, "message": str(exc)}]
    if not rules and not errors:
        errors = [{"phase": "setup", "rule_id": None, "path": None,
                   "message": "no stable rules discovered: cannot report a clean scan"}]
    findings, cache, failed, sizes = [], {}, set(), {}
    for rule in rules:
        try:
            files = collect(target, rule["applies_to"]["glob"], sizes)
            if not files:
                continue
            raw = _checked(_load_detector(rule, root).run(files))
            for f in raw:
                if rule.get("suppressible", True) and is_suppressed(f, rule["id"], cache):
                    continue
                findings.append(_finding(rule, f))
        except OSError as exc:
            failed.add(rule["id"])
            errors.append({"phase": "read", "rule_id": rule["id"], "path": getattr(exc, "filename", None),
                           "message": str(exc)})
        except Exception as exc:  # noqa: BLE001 - a broken detector is an error, never a clean result
            failed.add(rule["id"])
            errors.append({"phase": "detector", "rule_id": rule["id"], "path": rule["detector"],
                           "message": f"{type(exc).__name__}: {exc}"})
    status = "error" if errors else ("findings" if any(f["blocking"] for f in findings) else "ok")
    return {
        "mode": "standalone", "status": status,
        "summary": {"rules_discovered": len(rules), "rules_executed": len(rules) - len(failed),
                    "findings": len(findings), "errors": len(errors)},
        "findings": findings, "errors": errors,
    }
