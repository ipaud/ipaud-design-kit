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


def probe(home: Path) -> dict | None:
    """The contract AKOS speaks, or None if it predates rule roots or speaks another."""
    try:
        proc = _akos(home, "rules", "contract")
        contract = json.loads(proc.stdout) if proc.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None
    if isinstance(contract, dict) and contract.get("rule_roots") is True \
            and contract.get("rule_contract") == SUPPORTED_RULE_CONTRACT:
        return contract
    return None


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
