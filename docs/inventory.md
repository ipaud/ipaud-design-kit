# Capability inventory (2026-12-10)

Checked against the actual repositories: AKOS 1.21.0 (`main`, tag `v1.21.0`) and Design Kit 0.2.0 → 0.23.0.

## AKOS

| Area | What exists | Where |
|---|---|---|
| Doctrine | constitution (safety floor: security, accessibility basics, data integrity), authority levels L0–L4, source policy with intake gate | `core/` |
| Reasoning profiles | Prototype, Startup MVP, Production, Enterprise, Game Dev, Internal Tool; lens weights per profile | `core/reasoning-profiles.md`, `rules/rule_schema.py` |
| UX / frontend packs | `ux/{refactoring-ui RU, apple-hig AHE, wcag WC, material-design, don-norman, laws-of-ux, nielsen-norman-group, steve-krug, universal-principles-of-design}`, `frontend/{design-systems, css, html, react, typescript, seo}`, `mobile/{responsive-web, touch-ergonomics}`, `content/{ux-writing, gov-uk-content-design}` | `packs/` (64 packs, all stable) |
| Personal design rules | anti-template stance and checklist, personality never overrides WCAG, tokenized Tailwind; four async states; 320px | `packs/personal/pau-avila/design-language.md`, `ux-preferences.md` (Level 0) |
| Executable rules | 10 rules (security, devops, accessibility, meta); Level A/B; registry + detector contract; no design rules | `rules/`, `docs/rules/authoring-rules.md` |
| Suppression | `akos:allow RULE_ID` in a comment, 5-line window; `suppressible: false` for floor rules | `rules/runner.py` |
| Scoring | 0–100 per dimension, deductions by severity, caps; Review Summary with Coverage and Confidence | `core/scoring-model.md`, `core/review-pipeline.md`, `scoring/` |
| Evidence / confidence / coverage | Certain/High/Moderate/Low per finding; Inspected / Not inspected | `docs/scoring/evidence-confidence-coverage.md` |
| History | `akos history record|list|show|compare` into `.akos/reviews/` | `schemas/history.py` |
| Benchmarks | 33 cases, recall/precision per run, `real-*` cases | `benchmarks/` |
| Agents / skills / workflows | 14 reviewer agents (UX, accessibility, frontend, copy…), `akos` and `akos-review` skills, 10 workflows (e.g. `ui-screen-review`) | `agents/`, `skills/`, `workflows/` |
| Integrations | Claude Code plugin + skills/agents symlinks; Codex plugin + skills; project templates (AGENTS.md, CLAUDE.md, Cursor, Gemini) | `.claude-plugin/`, `.codex-plugin/`, `install.sh`, `templates/` |
| New on the branch | external rule roots (`--rules-root`), `akos rules contract`, benchmark `--root`; ADR 0001 | `docs/contracts/external-rule-root.md` |

Not in AKOS: rendered-page checks, screenshots, visual regression, design tokens, DESIGN.md, design profiles, motion guidance as executable rules.

## Design Kit

| Area | 0.2.0 | 0.23.0 |
|---|---|---|
| Packaging | Claude Code plugin, no install script, no git, no license | same, plus a marketplace manifest for `/plugin marketplace add`; git repo; MIT license |
| Skills | 11 (`init, audit, ux-audit, deslop, redesign, design-system, visual-qa, apple, motion, review, scan`), all user-invoked | `scan, audit, review, deslop, visual-qa` updated for akos/standalone modes |
| Agents | 4 read-only (accessibility, design-director, design-reviewer, ux-researcher) | unchanged |
| Profiles | 8 prose files | + v1 frontmatter contract (axes, `intended_signals`) |
| Detectors | 12 regex rules, P1–P3, no confidence or evidence, 2 tests | 12 AKOS-contract rules (0.4) with level, confidence, evidence, recommendation |
| Runner | one scanner | AKOS when compatible, else standalone subset; same JSON and exit codes |
| Tests / benchmarks | 2 tests, no corpus | 167 tests (20 need Playwright), 35 benchmark cases in AKOS format (5 from real shapes); CI workflow with standalone and full jobs (`scripts/check.sh`) |
| Scoring | weighted rubric (manual) | rubric is standalone-only; AKOS scoring in akos mode |
| Templates | DESIGN.md, CLAUDE.md, AUDIT.md | DESIGN.md gets `design_profile:` frontmatter |
| Browser / Lab | prose only (Playwright optional, manual install) | Design Lab in `lab/`: Audit Viewer, AKOS history, Tokens Studio, exports (0.5); capture, render checks and visual regression with the user's own Playwright (0.6); Motion Lab and Style Comparator (0.7); rendered evidence tied to static findings (0.8); render checks for five design rules (0.9); AKOS attaches the evidence to findings (0.10); dark-selector and Tailwind v3 token exports (0.11); Component Lab through the project's Storybook (0.12); story runs in the rendered evidence (0.13); Storybook theme globals, args variants and focus/hover shots (0.14); contrast checks in focus and hover states (0.15); state contrast on pages (0.16); focus not obscured (0.17); target size (0.18); text contrast at rest (0.19); text spacing (0.20); keyboard traps (0.21); elements of pages, a harness without Storybook (0.23) |
