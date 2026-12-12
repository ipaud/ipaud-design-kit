#!/usr/bin/env python3
"""Design Kit scan: run the Kit's rules through AKOS when a compatible AKOS is
present, otherwise through the standalone runner. Read-only: no network, no
installs, no writes. Findings are evidence for review, not verdicts.

Exit codes (same as AKOS): 0 complete, nothing blocking; 1 incomplete scan or
usage error; 2 complete with a blocking finding, or one at/above --fail-on.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import akos_bridge  # noqa: E402
import standalone  # noqa: E402

ORDER = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
EXIT = {"ok": 0, "error": 1, "findings": 2}
EVIDENCE_CONTRACT = 1  # AKOS external evidence contract this Kit writes


def markdown(result: dict) -> str:
    s = result["summary"]
    out = [f"# Design Kit scan ({result['mode']} mode)", "",
           f"Status: {result['status']} · rules run: {s['rules_executed']}/{s['rules_discovered']} · "
           f"findings: {s['findings']} · errors: {s['errors']}", "",
           "Static signals, not confirmed defects. Nothing here verifies rendered contrast, layout or UX.", ""]
    for e in result["errors"]:
        out.append(f"- ERROR [{e['phase']}] {e.get('rule_id') or ''} {e['message']}")
    for f in sorted(result["findings"], key=lambda f: -ORDER.index(f["severity"])):
        ev = f["evidence"][0]
        loc = json.dumps(f"{ev['path']}:{ev['line_start']}", ensure_ascii=False).replace("`", "\\u0060")
        out.append(f"- {f['severity']} · {f['rule_id']} (Level {f['level']}, {f['confidence']}) · `{loc}` · "
                   f"{f['recommendation']}")
    return "\n".join(out) + "\n"


class UsageParser(argparse.ArgumentParser):
    """argparse exits 2 on a usage error; here 2 means a blocking finding, so usage errors exit 1 (as AKOS)."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def main(argv=None) -> int:
    ap = UsageParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", type=Path)
    ap.add_argument("--mode", choices=["auto", "akos", "standalone"], default="auto")
    ap.add_argument("--akos-home", help="AKOS checkout to use (default: $AKOS_HOME, then `akos` on PATH)")
    ap.add_argument("--profile", help="AKOS reasoning profile (default: the project's .akos/config.md)")
    ap.add_argument("--format", choices=["json", "markdown"], default="markdown")
    ap.add_argument("--fail-on", choices=ORDER, help="Also exit 2 on a finding at or above this severity")
    ap.add_argument("--evidence", type=Path, metavar="FILE",
                    help="Rendered evidence (.ipaud/lab/evidence.json) for AKOS to attach as `observed` (akos mode)")
    a = ap.parse_args(argv)
    target = a.target.resolve()
    if not target.is_dir():
        ap.error(f"not a directory: {target}")

    home = contract = None
    if a.mode != "standalone":
        home = akos_bridge.locate(a.akos_home)
        if a.akos_home and home is None:
            print(f"error: --akos-home {a.akos_home} has no bin/akos", file=sys.stderr)
            return 1
        contract, why = akos_bridge.probe(home) if home else (None, "")
    if a.mode == "akos" and not contract:
        print(f"error: AKOS at {home} is not usable: {why}" if home else
              "error: no AKOS found (looked at --akos-home, $AKOS_HOME, PATH)", file=sys.stderr)
        return 1

    evidence = a.evidence.resolve() if a.evidence else None
    speaks = contract and type(contract.get("evidence_contract")) is int and contract["evidence_contract"] == EVIDENCE_CONTRACT
    if evidence and not speaks:
        print("note: --evidence needs an AKOS that reads external evidence; ignored. "
              "The Design Lab's Audit view shows it.", file=sys.stderr)
        evidence = None
    if contract:
        try:
            code, result = akos_bridge.run(home, target, a.profile or akos_bridge.project_profile(home, target),
                                           evidence)
        except (akos_bridge.BridgeError, OSError, subprocess.SubprocessError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        result["akos_version"] = contract.get("akos_version")
    else:
        if a.mode == "auto":
            print(f"note: AKOS at {home} is not usable ({why}); running standalone. Nothing was installed." if home else
                  "note: no compatible AKOS found; running standalone. Nothing was installed.", file=sys.stderr)
        result = standalone.scan(target)
        code = EXIT[result["status"]]

    print(json.dumps(result, indent=2, ensure_ascii=False) if a.format == "json" else markdown(result), end="\n")
    if code == 0 and a.fail_on and any(ORDER.index(f["severity"]) >= ORDER.index(a.fail_on)
                                       for f in result["findings"]):
        code = 2
    return code


if __name__ == "__main__":
    sys.exit(main())
