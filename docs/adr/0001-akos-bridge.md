# 0001. Detectors live in the Kit and run through AKOS when it is present

- Status: Accepted
- Date: 2026-12-10

## Context

v0.2 shipped one regex scanner (`scripts/scan.py`, 12 rules, P1–P3 severities, no confidence, no evidence). AKOS already has a rule engine with a stricter contract, suppression, profile-aware severity, scoring, review merge and history. Running two engines would give the same project two incompatible verdicts. Moving the detectors into AKOS would put optional, opinionated design heuristics into a public core and make the Kit useless without it.

## Decision

- The Kit is an AKOS **external rule root** (`rule-root.yaml`, `DK_` prefix). Its detectors follow the AKOS v1 rule contract.
- `scripts/scan.py` hands the scan to AKOS when `akos rules contract` reports contract 1, and to `scripts/standalone.py` otherwise. The standalone runner is a compatible subset (same registries, detector contract, suppression directive, exit codes and JSON), with no profiles, scoring or history.
- Five detectors ported in this phase; seven planned in [detector-migration.md](../detector-migration.md).
- Visual direction (design profiles, DESIGN.md) is separate from AKOS reasoning profiles and never relaxes the safety floor.

## Consequences

- One verdict per project. AKOS owns scoring and the Review Summary; the Kit's rubric is a standalone fallback.
- Every detector carries a level, confidence, evidence and recommendation, and has positive, negative and edge benchmarks runnable by both runners.
- A small parser and runner are duplicated in the Kit for standalone mode. The parity test and the parser-equivalence test guard the drift.
- Pointing AKOS at the Kit runs the Kit's Python. That trust is explicit per invocation (`--rules-root`).
