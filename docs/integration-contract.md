# AKOS ↔ Design Kit integration contract

Version 1. The AKOS side is defined in AKOS `docs/contracts/external-rule-root.md`; this page is the Kit side.

## Roles

| | AKOS | Design Kit |
|---|---|---|
| Owns | knowledge packs, authority model, reasoning profiles, rule engine, suppression, scoring, Review Summary, review history | design detectors, design profiles, DESIGN.md template, design skills and agents |
| Runs | every rule, its own and the Kit's | nothing by itself when AKOS is present; its standalone runner otherwise |
| Writes | `.akos/reviews/` via `akos history record`, only when a review is recorded | nothing (stdout only); `.ipaud/audit.md` only if the user allows it in the audit skill |

## Detection (scripts/akos_bridge.py)

1. `--akos-home PATH`, then `$AKOS_HOME`, then `akos` on `PATH`. No disk search, no default path guess.
2. `akos rules contract` must print `{"rule_contract": 1, "rule_roots": true, ...}`. Anything else (old AKOS, other contract, crash) means **not compatible**.
3. Compatible: `akos rules run <target> --rules-root <kit> --domain design --format json [--profile P]`.
4. Not compatible or absent: standalone runner, with one notice on stderr. Nothing is installed or suggested for install automatically.
5. Compatible but the run returns no JSON: exit 1. It never falls back silently, because a broken AKOS run is not a clean scan.

## Profile resolution

- Reasoning profile (AKOS): `--profile`, else `profile:` from `<target>/.akos/config.md`, read only after `akos check-config <target>` exits 0. Never written.
- Design profile (Kit): `design_profile:` in the project's `DESIGN.md` frontmatter. Read by skills and reviewers, not by detectors. See [profiles-contract.md](profiles-contract.md).
- Personal rules (AKOS Level 0, `packs/personal/<name>/design-language.md`): read by the AKOS skills when they load; the Kit never reads or writes that layer itself.

## Rule root

`rule-root.yaml`: `schema_version: 1`, `name: ipaud-design-kit`, `id_prefix: DK_`, `akos_rule_contract: 1`. Rules live in `rules/design/` in the AKOS v1 registry contract (`docs/rules/authoring-rules.md` in AKOS).

## Findings

Same JSON in both modes: `{mode, status, summary, findings[], errors[]}`, plus `akos_version` in akos mode. Each finding: `rule_id, title, domain, level, severity, confidence, evidence[{path, line_start, line_end, snippet}], recommendation, blocking`. Exit codes: 0 complete and nothing blocking, 1 incomplete or usage error, 2 a blocking finding (or `--fail-on`).

In akos mode, findings enter the AKOS review as part of its deterministic pass, and the AKOS Review Summary scores them (`core/scoring-model.md`). The Kit's `references/rubric.md` is for standalone mode only; its numbers are not comparable with AKOS scores.

Suppression is the AKOS directive in both modes: `akos:allow DK_RULE_ID` in a comment on the evidence line or the four lines above. AKOS mode lexes JS-family comments exactly; standalone approximates (comment opener earlier on the line).

## Rendered evidence

`.ipaud/lab/evidence.json` is also an AKOS external evidence file (`docs/contracts/external-evidence.md` in AKOS): it declares `akos_evidence_contract: 1` and `source: ipaud-design-kit lab`, and each entry carries `rule_id`, `path` (relative to the project), `line`, `status`, `reason` and `stale`; the Kit's own keys (`matched_by`, `rules`, `sources`) ride along and AKOS ignores them. Findings without a valid path and line are left out, because AKOS refuses a whole file over one bad entry.

`scan.py --evidence FILE` passes it to `akos rules run --evidence` when the probe reports `evidence_contract: 1`; otherwise (older AKOS, standalone) it prints a note and ignores it. AKOS attaches each entry to the finding with the same rule, path and line as `observed` and never changes a severity, status or exit code. Scan the same folder the evidence was built for, or entries stay unmatched (`summary.observed.unmatched`).

## Compatibility

| AKOS | Kit 0.3 behaviour |
|---|---|
| no `akos rules contract` (≤ 1.20.0) | standalone |
| `rule_contract: 1` | akos mode |
| `evidence_contract: 1` as well | akos mode, and `--evidence` is passed through |
| `rule_contract` ≠ 1 | standalone until the Kit supports it |
| absent | standalone |

The parity test (`tests/test_bridge.py`, with `AKOS_REAL_HOME` set) asserts both modes report identical findings on the benchmark corpus.
