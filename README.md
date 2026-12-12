# IPAUD Design Kit

**English** · [Español](README.es.md)

A Claude Code plugin for auditing and improving web interfaces with evidence. It gives Claude a set of design and UX skills, a static scanner with twelve design rules, and a local **Design Lab** that screenshots your running app and checks what a person would actually see: contrast, focus, target size, text spacing, motion and visual regressions.

It reviews before it changes anything. It never installs dependencies, never touches production, and never edits your code unless you ask.

MIT licensed. Works on its own, and plugs into [AKOS](https://github.com/ipaud/AKOS) when you have it.

## Install

Inside Claude Code:

```
/plugin marketplace add ipaud/ipaud-design-kit
/plugin install ipaud-design-kit@ipaud-design-kit
```

Or from a local clone: `claude --plugin-dir /absolute/path/to/ipaud-design-kit`.

To update later: `/plugin marketplace update`, then restart the session. If the commands do not show up, check your Claude Code version and restart the session.

**Requirements:** Python 3 (tested with 3.12). Everything else is optional and never installed for you:

| Optional | Unlocks |
|---|---|
| [AKOS](https://github.com/ipaud/AKOS) 1.21.0+ | the Kit's rules run inside AKOS: shared suppression, severity per profile, Review Summary, review history, rendered evidence attached to findings. An older AKOS is skipped with a note and the Kit runs standalone |
| Node.js, and Playwright in your project (`npm i -D playwright`, then `npx playwright install chromium`; a monorepo root or `--playwright-dir` works too) | Design Lab captures, render checks, visual regression, motion comparison |
| Storybook | capturing components story by story (without it, capture them by CSS selector) |

## First run

In your project, inside Claude Code:

```
/ipaud-design-kit:init     # writes design docs (DESIGN.md), never touches the app
/ipaud-design-kit:audit    # UI and UX audit, report only
```

None of the skills runs on its own: you call each one.

## Skills

All commands take the `/ipaud-design-kit:` prefix.

| Command | What it does |
|---|---|
| `init` | Sets up the project's design documentation without changing the app |
| `audit` | Audits the UI and UX of an existing app, without editing production code |
| `scan` | Runs the static scanner and triages its findings in context |
| `ux-audit` | Reviews task flows, information architecture and usability |
| `deslop` | Finds generic "AI-looking" visual patterns; review only by default |
| `redesign` | Proposes a phased redesign with an explicit direction, for your approval |
| `design-system` | Creates or refines design tokens and component contracts |
| `motion` | Designs purposeful, accessible microinteractions and transitions |
| `apple` | Applies Apple-inspired web design principles, without Apple branding |
| `visual-qa` | Validates the interface with browser evidence and regression checks |
| `review` | Independent design review of a proposed or finished change |

Also included: four read-only review agents (design reviewer, design director, UX researcher, accessibility reviewer), eight visual direction profiles (`profiles/`) and templates for `DESIGN.md`, `AUDIT.md` and `CLAUDE.md`.

A typical flow: `init` and `audit` → `ux-audit` and `deslop` to rank problems → `redesign` with three comparable options and your approval → `design-system` to write it down → implementation in phases, only when you authorize it → `visual-qa` and `review`.

## Static scanner

Reads your source files. No network, no installs, no writes.

```sh
python3 scripts/scan.py /path/to/project --format markdown
python3 scripts/scan.py /path/to/project --format json --fail-on MEDIUM
```

| Rule | Flags |
|---|---|
| `DK_FOCUS_OUTLINE_REMOVED` | focus outline removed with no visible replacement nearby |
| `DK_MOTION_NO_REDUCED_MOTION` | looping animation with no reduced-motion handling |
| `DK_FIXED_WIDTH_OVERFLOW` | fixed width of 400px or more with no responsive limit |
| `DK_TINY_TEXT` | text below 12px |
| `DK_TRANSITION_ALL` | transition on all properties |
| `DK_GLASS_NO_FALLBACK` | backdrop blur with no fallback or reduced-transparency handling |
| `DK_GRADIENT_TEXT` | gradient-filled text with no solid fallback colour |
| `DK_RADIUS_SCALE_DRIFT` | many unrelated literal corner radii |
| `DK_SHADOW_SCALE_DRIFT` | many unrelated literal shadows |
| `DK_RAW_COLOR` | literal colour outside a token definition |
| `DK_GENERIC_COPY` | placeholder or stock interface copy |
| `DK_IMPORTANT` | `!important` declaration |

Each finding carries a level (A: the text match is the answer; B: a signal to confirm), severity, confidence, evidence and a recommendation. A gradient, a shadow, a large radius or transparency is never a finding by itself: the rules flag what breaks for people (a removed focus style, a missing fallback, motion that never stops) and scales that drift, not taste. Static rules read code; they never measure contrast. The Design Lab does that on the rendered page.

To silence one finding, add `akos:allow DK_RULE_ID` in a comment on its line or up to four lines above.

**With AKOS:** found through `--akos-home`, `$AKOS_HOME` or `akos` on your `PATH`, the rules run inside AKOS. Without it, the standalone runner reports the same findings, without profiles or scores. Exit codes: 0 complete, 1 incomplete scan or usage error, 2 a blocking finding (or one at or above `--fail-on`). With AKOS, `--evidence .ipaud/lab/evidence.json` (written by the Lab, below) makes AKOS attach what the rendered page showed to each finding, without changing its severity.

## Design Lab

A local page for your project's design evidence:

```sh
python3 lab/server.py /path/to/project
```

It binds to `127.0.0.1` only, makes no network calls, and writes its working files to `.ipaud/lab/`. `.ipaud/` carries its own `.gitignore`, so nothing in it is committed. It changes project files only through an export you previewed and confirmed. Inside Claude Code, the `scan` skill can start it for you.

| View | What you get |
|---|---|
| **Audit** | Scanner findings, filterable by severity, rule, confidence and path; **Attach rendered evidence** ties each one to the latest render checks (see below) and saves `.ipaud/lab/evidence.json` |
| **History** | AKOS review history from `.akos/reviews/`, read-only, scores compared |
| **Tokens** | Your global CSS custom properties (`:root`, `html`, theme selectors), editable in memory; export `tokens.css`, the tokens section of `DESIGN.md` or a Tailwind v3 theme; preview token edits on real pages before and after |
| **Visual** | Screenshots of your running dev server across widths and light/dark themes, render checks, and visual regression against a baseline you approve |
| **Motion** | Every animation and transition with its duration and curve, plus a rendered pass with reduced motion on, element by element |

### What Visual captures

Three spaces, each with its own baseline:

- **Pages:** the routes you list.
- **Storybook stories:** picked from your running Storybook, with optional theme globals, an args variant and focus and hover shots.
- **Elements of pages:** a route and a CSS selector per line (`/ header nav`), up to 30, for projects without Storybook. The first element that matches is shot and checked on its own. Keyboard traps and Tab order need the whole page, so they run on page captures only.

### Render checks

Measured in the browser, on what is rendered:

| Check | Standard |
|---|---|
| text contrast at rest, on hover and on focus | WCAG 1.4.3 |
| a visible change on focus | `DK_FOCUS_OUTLINE_REMOVED` |
| focus indicator contrast, 3:1 | WCAG 1.4.11 |
| focus not hidden by sticky headers or banners | WCAG 2.4.11 |
| keyboard traps | WCAG 2.1.2 |
| target size | WCAG 2.5.8 |
| text spacing override cuts no text | WCAG 1.4.12 |
| infinite animations stop with reduced motion | `DK_MOTION_NO_REDUCED_MOTION` |
| horizontal overflow, tiny text | `DK_FIXED_WIDTH_OVERFLOW`, `DK_TINY_TEXT` |
| gradient text contrast, glass panel contrast, `transition: all`, radius and shadow scale drift | the Kit's rules |

The Lab uses your project's own Playwright. It loads only `localhost`, `127.0.0.1` or `[::1]`, and blocks and counts every request to anywhere else. Use the host your dev server prints: Next.js, for one, blocks its dev resources for other origins.

### Rendered evidence

Each static finding of a rule with a render check gets one status. It never changes a severity or a score.

| Status | Means |
|---|---|
| *matched* | the check failed, and a failing element's id or class appears in the finding's code (or a failing story renders its component): a name match, a strong lead, not proof |
| *reproduced* | the check failed on the tested pages, but no failing element could be tied to this finding |
| *not reproduced* | the check passed on every tested page and width; the finding may sit on a page or state that was not captured, so it is not a false positive by default |
| *untested* | the rule has no render check, or no capture ran it |

Design and security model: [docs/design-lab-architecture.md](docs/design-lab-architecture.md).

## What it never does

- Install anything: AKOS, Playwright, MCP servers or packages.
- Deploy, push, or change production data.
- Edit your code without an explicit request; audits and scans are read-only.
- Send your code or screenshots anywhere: the scanner and the Lab stay on your machine.
- Copy third-party code, fonts or branding.

Optional third-party skills and tools that pair well with the Kit are listed in [references/integrations.md](references/integrations.md). Review them before installing.

## Development

```sh
python3 scripts/validate.py                          # structure, manifests, versions
python3 -m unittest discover -s tests -v             # tests (browser and AKOS tests skip without them)
scripts/check.sh standalone                          # what CI runs without AKOS and Playwright
AKOS_HOME=/path/to/AKOS IPAUD_TEST_PLAYWRIGHT_DIR=/path/with/node_modules/playwright scripts/check.sh full
```

`check.sh` also needs Node.js (it syntax-checks the Lab's browser script). CI runs both jobs. `full` pins AKOS by commit and Playwright by lockfile, and fails if any test is skipped.

More: [CHANGELOG](CHANGELOG.md) · [ROADMAP](ROADMAP.md) · [AKOS integration contract](docs/integration-contract.md) · [rule migration notes](docs/detector-migration.md) · [design profiles contract](docs/profiles-contract.md) · [comparison with other design skills](docs/gap-matrix.md) · [risks](docs/risks.md) · [decisions](docs/adr/)

## License

[MIT](LICENSE)
