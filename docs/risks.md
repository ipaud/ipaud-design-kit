# Risks and compatibility

| Risk | Impact | Mitigation in 0.6 | Next |
|---|---|---|---|
| A rule root runs Python with the user's privileges | code execution if pointed at an untrusted root | AKOS loads roots only from an explicit `--rules-root` flag; never from env, config or disk search; out-of-root detectors and duplicate ids fail closed | sign or hash rule roots if the Kit is ever distributed |
| Level B noise | review fatigue, findings ignored | honest levels and confidence; LOW for polish; real-run fixes (see detector-migration.md); findings framed as "verify" | track dismissed findings per rule across real runs |
| Aesthetic choices read as defects | wrong redesign advice | no rule flags a gradient, shadow, radius or translucency by itself; `intended_signals` per profile | gradient-text and radius-drift rules stay narrow |
| Contract drift between AKOS and Kit | wrong or missing findings | `akos rules contract` feature probe; Kit falls back to standalone on any other contract; parity test on the corpus | bump `akos_rule_contract` on any breaking change |
| Standalone parser/runner diverges from AKOS | different results by mode | parser-equivalence test against AKOS `yaml_subset`; mode-parity test; registries limited to a two-level YAML subset | run both tests in CI once the Kit has CI |
| Build output (`out/`) and minified bundles | duplicated findings at unreadable locations (seen on a static-export site) | every Kit rule skips minified/generated files | propose `out` for AKOS's ignore list, with evidence |
| Hidden folders are scanned in akos mode | duplicated findings from copied worktrees (seen on a real project) | documented; scan `src/` | propose pruning tool worktree folders in AKOS, with evidence |
| Large repositories exceed AKOS budgets | scan fails closed (exit 1), no result | documented; scan a subdirectory | pass `--max-files` through `scan.py` if it recurs |
| Snippets in JSON output | source lines leave the machine if the JSON is shared | AKOS contract requires a snippet (≤200 chars); markdown output prints none, as in v0.2 | `--no-snippets` if needed |
| Python shim on PATH (seen locally: a plugin shim that refuses `python3`) | AKOS or the Kit cannot start | `AKOS_PYTHON_BIN` for AKOS; run the Kit with a real interpreter | none: environment-specific |
| No license | the Kit cannot be shared or published | unchanged: local use only | choose a license before any publication |
| Design Lab is a local web server | another site or process could reach the API or write files | 127.0.0.1 only, Host check against DNS rebinding, per-run token in a custom header for every POST, CSP without inline script, writes only after a preview hash match, inside the project | none planned; do not add a `--host` option |
| Lab capture runs the user's dev server pages in Chromium | page scripts run; a page could try to call out | base URL limited to localhost; non-loopback traffic sent to a dead proxy (covers redirects, WebSockets, workers) plus interception that counts it; service workers blocked; tested against a LAN address; Playwright and Node are the user's own, never installed | none |
| Screenshots of private screens on disk | sensitive data in `.ipaud/lab/` | inside the project, gitignored by its own `.gitignore`, newest 10 runs and 3 comparisons kept | a clear-all button if asked |
| Style Comparator injects CSS into the user's page | a token value escaping its declaration | values pass the same validation as exports (no `;` or braces outside quotes and parentheses, no comment, backslash, `<>` or line break); the CSS lives only in that browser context, as a constructed stylesheet, so the page keeps its own CSP; the context has the same network locks | none |
| Lab exports overwrite project files | lost edits | diff preview, explicit confirm, SHA-256 of the previewed file required, atomic replace; DESIGN.md keeps everything outside the Lab's markers | none |
| Design render checks misread | a `glass-contrast` fail read as "glass is wrong", or a radius or shadow count read as a style verdict | fails are about contrast and drift, never the material; glass is a worst case over black or white (stated in the detail); nothing measured is `n/a`; the elements read are capped at 5,000, panels at 50, text inside panels at 500 and in-page time at 10 s, and the detail says when; elements that could not be measured are counted in the detail. The checks run in the page's own JavaScript, so a page that overrides `getComputedStyle` or canvas can forge or break its own results (never anything outside the browser) | none |
| Rendered evidence overclaims | a reviewer reads `matched` as proof, or `not_reproduced` as a dismissal | `matched` names the id or class that tied the element to the finding (heuristic, generic and scale-utility names ignored); `not_reproduced` lists the routes tested; severities and scores never change; files changed after the capture are marked stale. A project can plant its own `.ipaud/lab/` files, so the evidence is as trustworthy as the project folder | none |
| AKOS 1.20.0 lacks rule roots | akos mode unavailable until the AKOS branch is released | standalone mode is complete for all 12 rules | release AKOS with ADR 0001 after review |

## Guarantees kept

- AKOS without `--rules-root` behaves as before (all 489 unit tests, integration tests, doctor, strict validation, self-scan, freshness and the 33-case benchmark pass on the branch).
- No install step anywhere; no write to `packs/personal/`, `.akos/` or `~/.claude`.
- No new AKOS knowledge pack, so the source intake gate is untouched. No third-party text is copied; references are links.
