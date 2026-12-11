#!/usr/bin/env python3
"""Find a compatible AKOS and run the Kit's rules through it.

Read-only by design: it never installs AKOS, never writes files, and never
touches AKOS's personal layer (packs/personal/) or a project's .akos/. It
looks in exactly three places, in order: --akos-home, $AKOS_HOME, `akos` on
PATH. Compatibility is feature detection (`akos rules contract`), not a
version comparison.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
SUPPORTED_RULE_CONTRACT = 1
TIMEOUT_S = 600
PROFILE_RE = re.compile(r"^profile:\s*(.+?)\s*$", re.MULTILINE)


class BridgeError(RuntimeError):
    """AKOS was found and compatible but the run produced no usable result."""


def locate(explicit: str | None = None) -> Path | None:
    """An explicit --akos-home is used or rejected, never silently replaced."""
    if explicit:
        home = Path(explicit).expanduser()
        return home.resolve() if (home / "bin" / "akos").is_file() else None
    candidates = [os.environ.get("AKOS_HOME")]
    on_path = shutil.which("akos")
    if on_path:
        candidates.append(str(Path(on_path).resolve().parent.parent))
    for candidate in candidates:
        if candidate and (Path(candidate).expanduser() / "bin" / "akos").is_file():
            return Path(candidate).expanduser().resolve()
    return None


def _akos(home: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(home / "bin" / "akos"), *args], capture_output=True, text=True,
                          timeout=TIMEOUT_S, check=False)


def probe(home: Path) -> tuple[dict | None, str]:
    """The contract AKOS speaks, or None and why not: it did not run, predates rule
    roots, or speaks another contract. The reason names AKOS's own first error line, so
    an AKOS that is there but broken is not reported as missing."""
    try:
        proc = _akos(home, "rules", "contract")
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"`akos rules contract` could not run: {exc}"
    if proc.returncode != 0:
        first = next((line.strip() for line in proc.stderr.splitlines() if line.strip()), "no message")
        return None, f"`akos rules contract` exited {proc.returncode}: {first[:200]}"
    try:
        contract = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None, "`akos rules contract` did not print JSON"
    if not isinstance(contract, dict) or contract.get("rule_roots") is not True:
        return None, "this AKOS predates external rule roots (AKOS 1.21.0 or later is needed)"
    if contract.get("rule_contract") != SUPPORTED_RULE_CONTRACT:
        return None, f"it speaks rule contract {contract.get('rule_contract')!r}, this Kit speaks {SUPPORTED_RULE_CONTRACT}"
    return contract, ""


def project_profile(home: Path, target: Path) -> str | None:
    """The reasoning profile from target/.akos/config.md, read only after
    `akos check-config` accepts the file (repo config is untrusted data)."""
    config = target / ".akos" / "config.md"
    if not config.is_file() or _akos(home, "check-config", str(target)).returncode != 0:
        return None
    m = PROFILE_RE.search(config.read_text(encoding="utf-8", errors="replace"))
    return m.group(1) if m else None


def run(home: Path, target: Path, profile: str | None = None, evidence: Path | None = None) -> tuple[int, dict]:
    args = ["rules", "run", str(target), "--rules-root", str(KIT), "--domain", "design", "--format", "json"]
    if profile:
        args.append(f"--profile={profile}")
    if evidence:
        args += ["--evidence", str(evidence)]
    proc = _akos(home, *args)
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise BridgeError(f"akos rules run exited {proc.returncode} without JSON: {proc.stderr.strip()[:500]}") from exc
    return proc.returncode, {"mode": "akos", **result}
