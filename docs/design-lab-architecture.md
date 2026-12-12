# Design Lab: architecture

A local-only app for working on a project's design system with evidence. 0.5 built the first two phases (Audit Viewer, token model and exporters), 0.6 the third (capture, render checks, visual regression) and 0.7 the fourth (Motion Lab, Style Comparator) in `lab/`. Component Lab is still a plan, and these boundaries keep it from inventing a second engine.

## Principles

- Local only: binds to 127.0.0.1, no accounts, no telemetry, no network calls except the user's own dev server.
- Reads the project; writes only files the user exports, inside the project, after a confirmation.
- AKOS stays the engine: the Lab shows AKOS (or standalone) scan JSON and `.akos/reviews/` history; it never scores on its own.
- Every visual claim comes from a rendered page (Playwright), not from source text.

## Modules

| Module | Reads | Produces | Depends on |
|---|---|---|---|
| Tokens Studio | CSS custom properties, Tailwind theme, `DESIGN.md` | edited token set (in memory) | token model |
| Component Lab | the project's components rendered in isolation with synthetic data | state matrix (default, hover, focus-visible, disabled, loading, empty, error) | dev server, Playwright |
| Style Comparator | design profiles, token sets | side-by-side render of the same screens under two directions | Component Lab |
| Motion Lab | CSS animations and transitions | timing curves, reduced-motion preview | Playwright `reducedMotion` emulation |
| Audit Viewer | `scan.py --format json`, `.akos/reviews/*/report.json` | filterable findings, evidence jump-to-source, history compare | AKOS history (read-only) |
| Visual Regression | screenshots per route × viewport (390 / 768 / 1440) × theme | pixel and perceptual diffs against an approved baseline | Playwright |
| DESIGN.md exporter | token model, chosen profile | `DESIGN.md` frontmatter + token section, merged, never overwritten | token model |
| CSS variables exporter | token model | `tokens.css` with `:root` and theme blocks | token model |

## Shape

```
design-lab/
  server/   (Python stdlib http.server or a tiny Node server; local only)
    scan    -> runs scripts/scan.py, returns JSON
    history -> reads .akos/reviews (read-only)
    capture -> Playwright, writes screenshots under .ipaud/lab/ (gitignored)
    export  -> writes DESIGN.md / tokens.css after explicit confirmation
  web/      (static UI, no build step if possible)
  model/    tokens.json schema: {name, value, mode: light|dark, role}
```

## Phasing

1. Audit Viewer (reads existing JSON; no new capability, proves the shell). **Built in 0.5.**
2. Token model + CSS variables exporter + DESIGN.md exporter. **Built in 0.5.**
3. Playwright capture → Visual Regression and Component Lab. **Capture, render checks and Visual Regression built in 0.6; Component Lab in 0.12, through the project's own Storybook, and for projects without one in 0.23 (elements of pages)** (it needs a way to mount the project's components in isolation, which is framework-specific).
4. Style Comparator and Motion Lab. **Built in 0.7** (the comparator renders routes, not isolated components, until Component Lab exists).

Playwright is installed only by the user (`npx playwright install` with approval); the Lab detects it and degrades to "visual verification pending" without it.

## What 0.5 built

```
lab/
  server.py   stdlib ThreadingHTTPServer on 127.0.0.1; API + static page
  tokens.py   token model: extract, validate, render tokens.css / DESIGN.md section, safe write
  web/        index.html, app.js, app.css (no build step, no dependencies)
```

Run: `python3 lab/server.py <project> [--port N] [--scan-mode auto|akos|standalone] [--akos-home DIR]`. It prints the URL and runs until Ctrl+C.

| Endpoint | Method | Does |
|---|---|---|
| `/api/info` | GET | project path, scan mode, Kit version, design profiles |
| `/api/scan` | POST | runs `scripts/scan.py --format json` (one scan at a time, 600 s cap) |
| `/api/history`, `/api/history/<id>` | GET | reads `.akos/reviews/` with the same skip rules as `akos history`: staging dirs hidden, incomplete reviews listed as corrupt |
| `/api/tokens` | GET | global custom properties (`:root`, `html`, `:host`, `.dark`, `[data-theme]`, `@theme`, dark media) from the project's stylesheets |
| `/api/export/preview` | POST | renders `tokens.css` or the DESIGN.md token section; returns a diff and the current file's SHA-256; writes nothing |
| `/api/export` | POST | writes only with `confirm: true` and the SHA-256 from the preview; a changed file is refused (409) |

### Token model

`{name, value, mode: light|dark, role}`, roles `color radius shadow space font size motion other`. Role comes from the name first (Tailwind v4 namespaces like `--radius-*`, `--shadow-*`), then the value. Component-scoped properties (`.card { --pad }`) are not tokens. The first definition of a name and mode wins; a later different one is marked as a conflict. Tailwind v3 `tailwind.config.js` themes are not read (JavaScript, not data); a v4 `@theme` block is.

### Exports

- `tokens.css`: `:root` for light; dark under `.dark`, a `[data-theme|mode|color-scheme|appearance="dark"]` attribute, or `@media (prefers-color-scheme: dark) { :root }` alone, grouped by role. The choice is preset to where the project's dark tokens already are (`dark_style` from the token reader) and comes from a fixed list, so no request text becomes a selector. Path chosen by the user, relative, `.css`, inside the project.
- `tailwind.tokens.cjs` (0.11): a Tailwind v3 theme extension whose keys point at the variables (`colors.primary: hsl(var(--primary) / <alpha-value>)` for shadcn-style triplets, `borderRadius.DEFAULT: var(--radius)`, shadows, spacing, font families, durations and easings). Values stay in the CSS, so themes keep switching through it; the header says which `darkMode` matches the chosen dark selector (`["class", selector]`, Tailwind 3.2+) and to spread the file into `extend` next to the project's own keys. `<alpha-value>` (opacity modifiers such as `bg-primary/50`) needs Tailwind 3.3+ and applies only to bare HSL or RGB triplets; other colours map to plain `var()`. Values that fit no single key (`0.2s ease`, a bare `--spacing`) are listed as not mapped. Only validated names reach the file, as JSON strings, because the project's build will execute it. Size and other tokens have no unambiguous Tailwind key and are listed as not mapped. Only a file the Lab wrote (header line) is replaced.
- `DESIGN.md`: only the block between `<!-- ipaud-lab:tokens:start -->` and `<!-- ipaud-lab:tokens:end -->` is replaced (appended if missing); with a profile chosen, the `design_profile:` key too. Everything else stays byte for byte. Unmatched markers refuse the export.

### Security model

| Threat | Control |
|---|---|
| Other machines | bound to 127.0.0.1 only; no option to change it |
| DNS rebinding | every request must carry `Host: 127.0.0.1:<port>` or `localhost:<port>` |
| Cross-site requests (CSRF) | POST needs a per-run random token in `X-Lab-Token` and `Content-Type: application/json`; both force a CORS preflight the server never approves |
| Script injection from project data | the page builds DOM with `textContent` only (a test forbids HTML sinks); CSP `default-src 'none'; script-src 'self'` with no inline script |
| Writes outside the project | relative path only, no `..`, no symlinked target or parent outside the root, not under `.git`, fixed suffix |
| Overwriting someone's edit | write requires the preview's SHA-256; atomic replace through a temp file |
| CSS or Markdown injection via token values | values may not contain semicolons, braces, backticks, angle brackets or line breaks; names must match `--[A-Za-z0-9_-]+` |

| Losing a hand-written stylesheet | the CSS export refuses an existing file that does not start with the Lab's header; DESIGN.md keeps everything outside the markers |
| Corrupting a file | non-UTF-8 targets are refused; CRLF files keep CRLF; file mode is kept; read-only files are refused |

Not hardened for shared machines: any local user or process can fetch the page and read the per-run token. Run it on your own machine only.

The Lab's own UI is scanned by the Kit's rules in the test suite and must stay clean.

## What 0.6 built: Visual

```
lab/
  visual.py     job validation, Playwright detection, runs, baseline, image paths
  capture.mjs   runs under the user's Node with the user's Playwright
```

Flow: the user starts their dev server, enters its URL and routes in the Visual tab, and captures. The run holds full-page screenshots per route × viewport (390 / 768 / 1440 by default) × theme (`colorScheme` emulation), with animations frozen for stable pixels. Approving a run copies its screenshots to the baseline; later captures are diffed against it (per-pixel, channel tolerance 24 for antialiasing; the diff image shows changed pixels in red over a faded copy). When something below the fold is hidden (`opacity: 0`), the page is scrolled through once before it is read, half a viewport at a time (for at most 3 s, so a very long or endless page is woken in part), and back to where it was, and its finite time-based animations get up to 1.5 s more to end: content revealed on scroll (hidden until it is well inside the screen) is then measured as a reader sees it. Other scroll containers are not scrolled. A route the dev server answers with HTTP 400 or above is a capture error, not a page to judge: that includes a 401 or 403 login wall. A run records status `ok`, `partial` (some routes failed) or `error` (capture did not run), never silently clean. Contrast ratios are shown floored to one decimal, so 2.99:1 reads 2.9:1, never as meeting 3:1.

Use the host the dev server prints. Next.js blocks its development resources for other origins by default (`allowedDevOrigins`), so a Next app captured through `127.0.0.1` when it printed `localhost` never hydrates: client-side reveals, menus and effects do not run, and the checks read an unfinished page.

### Render checks

Rendered evidence for the static rules. A pass is not an accessibility audit.

| Check | For rule | How |
|---|---|---|
| overflow | `DK_FIXED_WIDTH_OVERFLOW` | page wider than the viewport; elements past the edge that are not inside a scroller |
| tiny-text | `DK_TINY_TEXT` | text elements under 12px, at the smallest viewport; visually hidden text (`clip`, 2px or smaller) is not counted |
| focus-visible | `DK_FOCUS_OUTLINE_REMOVED` | Tab through up to 60 elements; flag those whose outline, shadow, border, background, colour and underline do not change between focused and blurred |
| reduced-motion | `DK_MOTION_NO_REDUCED_MOTION` | with `reducedMotion: reduce` emulated, infinite animations still running |

### Where files go

`<project>/.ipaud/lab/`: `capture.json` (the last job), `runs/<UTC ms>-<id>/` (`shots/`, `diff/`, `run.json`), `baseline/` (`baseline.json` + PNGs). `.ipaud/.gitignore` ignores everything inside, so nothing is committed by accident. The newest 10 runs are kept; the baseline is a separate copy. A symlinked `.ipaud`, `.ipaud/lab` or `runs` is refused.

### Playwright

Found where Node would resolve it (the project or a parent folder, for monorepos) or given with `--playwright-dir`; Node from PATH or `--node`. Without either, the tab shows "visual verification pending" and the two commands to add Playwright to the project. The Lab never installs anything.

### Network

`base_url` must be `http(s)` on `localhost`, `127.0.0.1` or `[::1]`, without credentials; routes are paths without control characters, and each resolved URL must keep the base origin. Two layers keep the browser on the machine:

1. Chromium sends every connection except `localhost`, `127.0.0.1` and `[::1]` to a proxy on a closed port, so it fails at the network layer: redirects to another host, WebSockets, workers and IP literals included. Service workers are blocked.
2. Request and WebSocket interception abort what the page asks for on other hosts and count it in the run (`blocked_requests`, `blocked_hosts`).

Screenshots therefore show the page as it renders offline (no web fonts from a CDN, no analytics). That is intended: stable pixels and no data leaving the machine. A test serves a page that redirects, opens a WebSocket and fetches to the machine's own LAN address, and asserts that nothing arrives; it fails without layer 1.

Screenshot names are a readable slug plus a hash of the route, so `/a/b` and `/a-b` never share a file. Full-page shots taller than 8,000 px are clipped and marked. A diff that cannot be computed is recorded as `error` for that shot, without losing the run. Capture and approve take the same lock.

Not built in 0.6: perceptual diff (pixel diff with tolerance only), Component Lab, Python Playwright.

## What 0.7 built: Motion and Style Comparator

```
lab/
  motion.py    static motion inventory, easing curves, reduced-motion join
  compare.py   token edits rendered before / after on the user's routes
  capture.mjs  two more modes: "motion" and "compare"
```

### Motion tab

Static, no browser needed:

- Every `animation*` / `transition*` declaration, `@keyframes` and Tailwind motion class (`animate-*`, `transition*`, `duration-*`, `ease-*`) with file and line, selector or class list, durations, easings, whether it loops and whether it is reduced-motion handling (inside a `prefers-reduced-motion` query, or a `motion-safe:` / `motion-reduce:` variant). CSS defaults apply to shorthands (no time is 0s, no easing is `ease`); Tailwind defaults to classes (150ms and its default curve for `transition*`, the built-in `animate-*` timings).
- Summary: counts, distinct durations as a ruler, distinct easings drawn as curves (cubic-bézier and steps; `linear()` with stops is listed, not drawn). A Play button runs a dot along the curve at a chosen duration; with the viewer's own reduced-motion setting on, curves are drawn and never played.
- Facts, not verdicts: `DK_MOTION_NO_REDUCED_MOTION` and `DK_TRANSITION_ALL` judge. Many close durations or easings usually mean there is no motion scale yet.

Rendered, with the user's Playwright, against the dev server and routes from the Visual tab: each route loads twice, with `reducedMotion: no-preference` and `reduce`. For every element whose computed style animates or transitions (or that has running Web Animations), the two readings are joined by document position:

| Effect | Means |
|---|---|
| still loops | an infinite animation runs with reduced motion requested |
| unchanged | same duration either way (fine for colour fades; check movement) |
| reduced | shorter, or stops looping |
| stops | gone or under 10ms (the usual `0.01ms` reset) |

Up to 300 elements per route and mode. Motion driven by a JavaScript timer (`requestAnimationFrame` libraries) has no computed animation and is not seen. The last result is kept in `.ipaud/lab/motion.json`.

### Style Comparator (Tokens tab)

Takes the tokens edited in Tokens Studio, keeps those of the chosen theme, validates them like an export, and builds one rule:

```css
:root, .dark, [data-theme="dark"] {   /* or the light equivalents */
  --accent: oklch(80% 0.1 30) !important;
}
```

For each route (at most 10) at one viewport: load, screenshot (`a/`), add that rule as a constructed stylesheet (`document.adoptedStyleSheets`), screenshot (`b/`), diff. Constructed sheets are not governed by `style-src`, so the page keeps its own CSP (no `bypassCSP`: both screenshots render as users see the page); the network locks are the same as capture. A value that already ends in `!important` has it removed before the Lab adds its own. Nothing in the project changes. The newest 3 comparisons are kept in `.ipaud/lab/compare/`.

Limits: an edit beats the project's definition on those selectors; a project that sets the same token on a deeper element (`body.dark`, a component) keeps its own value there. Tailwind v3 configs and design profiles carry no token sets, so "two directions" means current versus edited values for now.

| Endpoint | Method | Does |
|---|---|---|
| `/api/motion` | GET | static inventory and summary, plus the last rendered comparison |
| `/api/motion/render` | POST | runs the rendered comparison (`base_url`, `routes`, optional `viewport`) |
| `/api/compare` | GET / POST | last comparison / run one (`base_url`, `routes`, `viewport`, `theme`, `tokens`) |
| `/api/compare/image/<id>/(a\|b\|diff)/<name>` | GET | only names the comparator wrote |

Both POSTs share the capture lock, need the Lab token like every POST, and refuse to run (writing nothing) without Playwright. Lab files are written through a helper that refuses a link in place of the file.

Not built: perceptual diff, Component Lab, comparing two design profiles (they have no token sets), Python Playwright.

## What 0.8 built: rendered evidence

```
lab/
  evidence.py   static findings x render checks -> .ipaud/lab/evidence.json (also a CLI)
```

The static rules are Level B: text cannot prove what renders. Four of them have a render check (Visual tab) and one also has the motion comparison (Motion tab). "Attach rendered evidence" in the Audit view, or `python3 lab/evidence.py <project> --scan scan.json [--run ID]`, joins them:

| Status | Means |
|---|---|
| `matched` | the check failed and a failing element's id or class appears in the finding's source (its line and the 6 above it, so a CSS rule's selector counts); `matched_by` names the token, check, route and viewport |
| `reproduced` | the check failed on the tested routes; no failing element could be tied to this finding |
| `not_reproduced` | the check passed on every tested route and viewport; the finding may sit on a route or state not rendered |
| `untested` | the rule has no render check, or no run ran it |

| Rule | Render check |
|---|---|
| `DK_FIXED_WIDTH_OVERFLOW` | overflow |
| `DK_TINY_TEXT` | tiny-text |
| `DK_FOCUS_OUTLINE_REMOVED` | focus-visible |
| `DK_MOTION_NO_REDUCED_MOTION` | reduced-motion, and elements that still loop in the motion comparison |
| five design rules | see 0.9 below |

A match is a lead, not proof: the name ties an element to the code, not this line to the failure. Capture records up to 50 failing elements per check as `{tag, id, classes}` for this; the source text is split into words once and looked up, so the cost stays linear in the text, with caps on checks, targets, tokens (2,000), lines per finding and a 30 s budget (findings past it are `untested`). Names too generic to tie an element to one finding (`flex`, `container`, Tailwind scale utilities like `p-4` or `text-sm`) are ignored; arbitrary values (`w-[520px]`, `text-[10px]`) count. A finding whose file changed after the run is marked `stale`. Source text is read only inside the project.

The file (`schema: ipaud-lab-evidence/1`) carries the run and motion comparison it used, per-rule status and per-finding status. It never changes a severity, a level or a score: in akos mode the review keeps AKOS's scoring and cites the status as evidence (the Kit's `review`, `audit` and `visual-qa` skills say how). Anyone who can write the project folder can write `.ipaud/lab/`, so the evidence is as trustworthy as the project: the file says so (`provenance`), and the Audit view shows the run, its base URL and that caveat.

| Endpoint | Method | Does |
|---|---|---|
| `/api/evidence` | POST | `{scan, run_id?}`: builds and saves the evidence (capture lock, Lab token) |

Not built: tying elements to findings by source maps (the match is by name).

## What 0.23 built: elements of pages (projects without Storybook)

```
lab/
  elements.py   route + CSS selector pairs -> an element capture in its own space
```

A project without Storybook still has its components on its pages. The Visual tab's third choice, **Elements of pages**, takes up to 30 lines of `route selector` (`/ header nav`, `/pricing .plan-card`): the route ends at the first space, the rest is a CSS selector. Each element is captured on its own page load, with the same viewports, themes and baseline handling as pages, in `.ipaud/lab/elements/` (separate from the pages' and the stories' baselines).

| Step | What happens |
|---|---|
| Find | the first element `document.querySelector` returns, waiting up to 5 s for one rendered after the load event (fetched data, Suspense, hydration). No match is a shot error (`no element matches .x on /`); an invalid selector is a shot error with the browser's message; more matches are noted on the shot (`2 elements match; the first is captured`) |
| Shoot | the element's own box, not the page, clipped (and marked) past 8,000 px like a page; a first match with no size (hidden, empty) is a shot error |
| Checks | the same render checks, reading only the element and what is inside it: tiny-text, target-size, text-spacing, text-contrast, the design checks and reduced-motion. Text over something painted outside the element (a hero image behind a card) is still left unjudged. `overflow` fails when an element inside goes past the viewport edge; the page's own width does not count. `target-size` judges spacing against the controls inside the element only, so a small button touching one outside it can pass here and fail on the page |
| Focus | each visible control inside the element (the element itself too, when it is one; up to 50) is focused in turn after one Tab, so `:focus-visible` styles apply as with the keyboard, and measured as the Tab walk measures: `focus-visible`, `focus-contrast`, `state-contrast` (focus) and `focus-obscured` |
| Hover | every visible control inside the element, as on pages (up to 20) |
| Not run | `keyboard-trap` and the Tab order: they need the whole page, so capture the page for those |

The selector is checked in Python (1-200 printable characters) and only ever reaches `document.querySelector` and Playwright's `css=` engine; routes are checked like page routes. Element runs do not feed the rendered evidence file yet: a selector names no source file to tie a finding to.

Also in 0.23, for every capture: lazy images are loaded and decoded before the shot (at most 3 s). Chromium only loads a lazy image near the viewport, often after a full-page or element shot is taken, so two captures of an unchanged page could differ.

## What 0.21 built: keyboard traps

`keyboard-trap` (WCAG 2.1.2, level A) rides on the `focus-visible` Tab walk (widest viewport, first theme, pages and stories). In headless Chromium, Tab past the last focusable element puts focus on `<body>`; the walk ends there. Focus is followed to the element that really holds it, through open shadow roots and same-origin frames (`document.activeElement` stays on the host or the `<iframe>` while focus moves inside); those inner stops count as Tab steps but are not read by the other focus checks (the `focus-visible` detail counts them), and a cross-origin frame is opaque: neither recorded nor read. Each element reached is recorded in a `WeakMap` kept on `window` under `Symbol.for("ipaud.tabWalk")` for the walk only, so meeting one again before `<body>` means focus is looping. The Lab then presses Escape and up to loop-size + 2 more Tabs: reaching `<body>`, an element never seen, or one seen before the loop means the loop lets go (a modal dialog keeping focus on purpose); otherwise the row fails with the first repeated element and the loop size.

| Walk | Row |
|---|---|
| reaches `<body>` | pass: "Tab went through N elements and left the page" |
| loops, Escape releases | pass, with the loop named |
| loops, Escape does not release | fail (WCAG 2.1.2) |
| 60 Tab stops without either | `n/a`: not decided |
| no focusable element | `n/a`: "no element reachable with Tab" |

Limits: only forward Tab and Escape are tried (Shift+Tab and other documented exits are not); a page that wraps Tab across all its elements on purpose is reported as a trap; traps reached only after an interaction (opening a menu) are not walked into; the other focus checks stop at the loop (past it Tab reaches nothing new); a cross-origin frame that itself traps focus is not seen. Escape and the extra Tabs change the page, so the walk stays the last check on a loaded page.

## What 0.20 built: text spacing

`text-spacing` (WCAG 1.4.12, AA) runs with `tiny-text` and `target-size`: narrowest viewport, first theme, pages and stories. It lists the containers that clip and hold text (`overflow` `hidden` or `clip` on either axis, or `-webkit-line-clamp`; not visually hidden ones; among the first 5,000 elements) and whether each already cuts its content (`scrollHeight` or `scrollWidth` past the client box). It then adds a constructed stylesheet (`adoptedStyleSheets`, not a `<style>` tag) with the criterion's values as `!important`: line height 1.5, paragraph spacing 2em, letter spacing 0.12em, word spacing 0.16em; after two frames it reads them again. A container that now cuts text that fitted before fails, listed as `a.btn cuts its text`; one that already cut it is counted apart. The stylesheet is removed after reading (the previous list is copied first: Chrome's `adoptedStyleSheets` is a live array) and the detail says so if the body's spacing did not come back. When the body does not take the spacing (a shadow root, a page that replaces the list), the row is `n/a`. Lab only (`rule_id: null`).

The stylesheet also sets `transition: none`, so the reads are not taken mid-transition; once it is removed, the transitions that removal starts are finished at once, and a capture that dies half-way still has the stylesheet taken out before the next checks. A line-clamped block that showed all its lines before and clamps with the spacing counts as cutting text.

Limits: text that spills out of a fixed-height box with `overflow: visible` and overlaps the next block is not seen; text inside shadow roots is not spaced; `!important` spacing set inline on an element wins over the override (on `<body>` that makes the row `n/a`; on any other element the element is read unspaced and passes); a fixed-height app shell whose content grows past it is reported, which is real clipping.

## What 0.19 built: text contrast at rest

`text-contrast` (WCAG 1.4.3, AA) runs with the design checks: widest viewport, every theme, pages and stories. Every element with a text node of its own (up to 5,000, 5 s a page; the detail says when a cap cut it) is measured with the same function as `state-contrast`: the text colour over the element's own background, composited over the solid backgrounds behind it (the canvas colour at the bottom), 4.5:1 or 3:1 for large text (24px, or 18.66px bold). Not judged: gradient-filled text (`background-clip: text`, which `gradient-text` measures) and transparent-filled text (`-webkit-text-fill-color`, which is used as the text colour when set); text over a background image; text over a gradient that it passes over only in part (against some of the colours that may be behind it and not others); text whose box overlaps something painted that is not its ancestor (an `<img>`, video, canvas or SVG, a background image, an absolutely or fixed positioned element with a fill: a hero title over a photo); text with a `text-shadow`; text inside an element or ancestor with `opacity` under 1; disabled controls and text inside them or a disabled `fieldset` (exempt in 1.4.3). Not counted: elements 2px or smaller, `visibility: hidden` or clipped (visually hidden). Over gradients, every colour that may be behind the text is tried: each stop and the blend halfway between two stops (a blend can be darker or lighter than both ends) over what lies below, and what lies below unless an opaque gradient that repeats on both axes hides it. Past 64 such colours the text is not judged. The text is judged when it passes, or fails, against all of them. A gradient layer that paints under 5% of its tile is texture (a dot grid, a 1.5px margin rule) and is left out; that share is read from hard px stops on horizontal or vertical linear gradients and on radial gradients that say `circle`, and any other layer (an ellipse, the radial default) counts as whole. Failures are grouped by element label and ratio, worst first, with a count; the detail breaks the not-judged count down by reason. Lab only (`rule_id: null`).

Limits: incidental text and logotypes (exempt in 1.4.3) are judged like any text; `mix-blend-mode`, filters and a `color-scheme` set below `<html>` are not seen; a painted element that overlaps text from above (a fixed header at load) also marks it not judged; gradient colours are tried wherever they fall, not where the text sits, and a blend is sampled at its middle only, and text that lands right on a texture dot is judged against the colour under the texture; SVG `<text>` and form field values are not read.

## What 0.18 built: target size

`target-size` (WCAG 2.5.8 Target Size (Minimum), AA) runs with `tiny-text`: narrowest viewport, first theme, pages and stories. It reads every element matching the Lab's control selector (`a[href]`, `button`, form fields, `summary`, `[role=button]`, `[role=link]`, focusable `[tabindex]`; up to 500) and follows the criterion:

| Case | Treatment |
|---|---|
| at least 24x24 CSS px | passes; a control's `<label>`s are added to its box first (clicking a label activates the control) |
| smaller | passes when a 24px circle centred on it meets no other target's box and no other undersized target's circle (the spacing exception); fails otherwise, listed as `button.icon 16x16 (next to button.close)` |
| inline link whose block holds text of its own (not only other controls' text) | exempt (inline exception): a link in a sentence is, a row of footer links or a breadcrumb is not |
| checkbox or radio with `appearance: auto` | exempt (user-agent control exception); `select` and `textarea` are measured |
| `:disabled` (also inside a disabled `fieldset`), `visibility: hidden`, `pointer-events: none`, 2px or smaller, moved off the page | not a target, not counted |

A link wrapped over several lines is sized by its largest line box. Targets nested in one another (a button inside a link) are not compared with each other; siblings inside the same card are. A failure inside the check gives an `error` row, never a lost route. Lab only (`rule_id: null`). Not handled: targets clipped by a collapsed `overflow: hidden` parent still count; the equivalent-control and essential exceptions need a person; overlapping targets are judged by their boxes, not by which one receives the click.

## What 0.17 built: focus not obscured

`focus-obscured` (WCAG 2.4.11, AA) runs inside the `focus-visible` Tab walk (widest viewport, first theme; pages and stories). For each focused element, once the page stops scrolling (smooth scrolling) and its focus transitions settle, nine points spread over its part inside the viewport are hit-tested with `elementFromPoint`. A hit covers the element when it is not the element, a descendant, an ancestor or one of its `<label>`s, and when it, or an ancestor not shared with the element, paints something: a background colour with any alpha (read through a canvas, so `oklab(… / 0)` counts as transparent) or image, an image, video, canvas or SVG, or its own text. All nine covered fails; some covered is counted as partly hidden (2.4.12, AAA: reported, not failed). An element entirely outside the viewport when focused (a closed drawer, a link moved off-screen) is counted apart and not failed: that is a focus-visibility question to check by hand. Elements 2px or smaller, with `clip`, `opacity: 0`, `visibility: hidden` or `pointer-events: none` are not judged: hit-testing passes through them (an `sr-only` checkbox styled through a sibling would otherwise read as hidden by its own decoration). Lab only (`rule_id: null`).

Limits: a covering layer that is itself translucent still counts as covering; content scrolled under a sticky header is found only where Tab's own scroll leaves it (the walk goes forward only); narrow viewports and the dark theme are not walked.

## What 0.16 built: state contrast on pages

Page captures (not stories) add two `state-contrast` checks per route, with the same measure as the story check (text against the control's own background over what is behind it; 4.5:1, or 3:1 for large text; disabled and faded controls not judged):

| State | Where | How |
|---|---|---|
| hover | widest viewport, every theme, before the Tab walk | the page's visible controls (`a[href]`, `button`, form fields, `[role=button]`, `[role=link]`, focusable `[tabindex]`), in document order, up to 20 among the first 50: each is read at rest (pointer parked on a spot with no control), hovered (1 s to reach it), then read again once its own and its children's finite animations and transitions end (at most 400 ms) |
| focus | widest viewport, first theme | each element the `focus-visible` Tab walk reaches (up to 60), read while focused, after the same wait |

One check per route and state sums them: how many measured, how many fail (each hovered one listed with its resting ratio), how many not judged and how many could not be hovered (covered, moved or re-rendered). The run stays `ok` either way. Not measured: hover in other viewports, focus in the dark theme, states that need a click (open menus, pressed), and text inside child elements with their own colour.

## What 0.15 built: contrast in focus and hover states

| Check | Where | Measures | Rule |
|---|---|---|---|
| `focus-contrast` | pages and stories, widest viewport, first theme, during the Tab walk of `focus-visible` | what focus itself adds: an outline (at least 1px) that focus changed, or else the widest outer `box-shadow` ring (no offset, no blur) that focus changed, against the solid colour behind it; fails under 3:1 (WCAG 1.4.11) | `DK_FOCUS_OUTLINE_REMOVED`, so it joins the evidence and AKOS's `observed` |
| `state-contrast` | story state shots (hover, focus) | the control's text colour against its own background composited over what is behind it, in that state and at rest; 4.5:1, or 3:1 for large text (WCAG 1.4.3). Disabled controls (exempt) and controls faded by `opacity` are not judged | none: shown in the Lab only, ignored by the evidence |

*Not measurable*, never a pass: indicators drawn only by a background, border or text change; a ring or outline that is already there at rest; the browser's default ring (`outline-style: auto`, painted in two tones); soft or offset shadows; anything over an image or gradient. A ring with a white offset is measured by its coloured outer band. Not measured: indicator area and thickness (WCAG 2.4.13), the dark theme and other viewports (the Tab walk runs at the widest viewport in the first theme), states on pages other than focus, and text inside child elements with their own colour.

## What 0.14 built: story themes, args and interaction states

Three optional fields in the Storybook form, all checked by `components.py` before the browser starts:

| Field | What it does | Limits |
|---|---|---|
| Theme global | the light and dark themes also set a Storybook toolbar global (`&globals=theme:dark`), for projects that theme stories from the toolbar (addon-themes and similar) rather than `prefers-color-scheme`. The route and shot names stay the same | name and values: letters, digits, `-`, `_`, up to 40 |
| Args | each picked story is captured twice: as is and with these args (`&args=label:Long+label;disabled:!true`), so the variant has its own route, shots and baseline | Storybook's URL syntax only: up to 8 `key:value` pairs in 250 characters, ASCII only, values a word, a number, `!true`, `!false` or `!null`, no `__proto__`/`constructor`/`prototype` keys; at most 15 stories |
| Interaction states | extra shots named `…__focus.png` / `…__hover.png` of the story's first visible control (`a[href]`, `button`, form fields, `[role=button]`, focusable `[tabindex]`), at the widest viewport in the first theme, each on a fresh load. Focus comes from the keyboard (Tab; `focus()` after a keyboard press when Tab lands elsewhere), so `:focus-visible` styles show | a story with no visible control among its first 50, or one that cannot be hovered or focused within 5 s, gets a `skipped` shot with a note: the run is not marked partial |

The last story capture's args, theme global and states come back into the form. State shots take part in visual regression like any other; render checks still run in the resting state only. Verified against a simulated Storybook preview that reads `globals` and `args` from the URL as Storybook does; not yet against a real Storybook.

## What 0.13 built: story runs in the rendered evidence

The newest story run that rendered joins the page run and the motion comparison in `evidence.json` (or the one named with `--story-run` / `story_run_id`). Capturing stories keeps each story's file (`importPath` from the index) in `run.json`. A finding is **matched** by a story when that story failed the rule's check and renders the finding's component, by file name: `Button.tsx`, `Button.module.css` and `Button/index.tsx` all belong to `Button.stories.tsx` (without a story file, the title's last part). `matched_by` names the story and the tie (`via: component name 'button'`); the AKOS reason says "in story button--primary of this component". Class and id ties work on story checks as on pages. Generic folder names (`src/index.ts`, `components/styles.css`) tie nothing. It is a name match, not proof: two components with the same name in different folders tie together. Story metadata in `run.json` is read with caps (300-character paths, one name per story), and an unreadable story space never hides the page and motion evidence. Rule status, staleness (against the older of the two runs) and the AKOS contract are unchanged; AKOS needed no change.

## What 0.12 built: Component Lab (Storybook)

```
lab/
  components.py   story index from the user's Storybook; stories -> capture routes
```

Mounting components needs the project's own build, providers and fixtures, which differ by framework. The Lab borrows the harness the project already has: its running Storybook. The Visual tab switches between **Pages** and **Storybook stories**. Stories are listed from Storybook's `index.json` (7+) or `stories.json` (6); docs entries are skipped. Up to 30 chosen stories are captured as `/iframe.html?id=<story>&viewMode=story`, with the same viewports, themes, render checks and visual regression as pages, and before each shot the capture waits for the preview to mark the story rendered (`sb-show-main`). Chosen ids are checked against the index before the browser starts, so a wrong address or a missing story fails at once. A story that throws is a shot error with Storybook's message; one that never marks itself rendered fails at the 30 s navigation timeout. React, Vue, Svelte and the rest render the same way.

| Security | How |
|---|---|
| Index fetch | Python, `localhost`, `127.0.0.1` or `[::1]` only, no proxy, redirects refused, 5 MB cap, 5 s per read and 10 s in total, two index loads at a time, at most 2,000 stories, names stripped of control characters |
| Story ids | `[a-z0-9][a-z0-9-]*` only (Storybook's sanitized ids), so a route cannot carry anything else |
| Files | `.ipaud/lab/components/` (runs, baseline, last job), separate from the pages' baseline; a linked folder is refused |
| Browser | the same locked Chromium as page captures: the stories run the project's code, as the dev server does |

Themes use `prefers-color-scheme` emulation (0.14 adds an optional Storybook toolbar global); rendered evidence reads story runs since 0.13. Verified against a simulated Storybook preview (its index and body classes) in the tests, not yet against a real project's Storybook.

Not built here: a harness for projects without Storybook (0.23 added elements of pages), story args or toolbar globals (0.14), interaction states (hover, open), component runs in the evidence file.

## What 0.10 built: AKOS reads the evidence

`evidence.json` doubles as an AKOS external evidence file (`akos_evidence_contract: 1`, `source`; see `docs/integration-contract.md`). `scan.py --evidence .ipaud/lab/evidence.json` in akos mode makes AKOS attach each status to its finding as `observed`, so the AKOS review cites it from the findings it already reads instead of from a second file. AKOS validates the whole file, strips control characters from its text, and never re-scores. Standalone mode and older AKOS ignore the flag with a note; the Audit view shows the evidence either way.

## What 0.9 built: design render checks

`capture.mjs` reads computed styles at the largest viewport of every capture (up to 5,000 visible elements, 50 translucent panels with 500 text elements inside them and 10 s a page; the detail says when a cap cut it, and counts elements it could not measure) and adds five checks. They feed `evidence.py` like the first four.

| Check | For rule | How | Themes |
|---|---|---|---|
| transition-all | `DK_TRANSITION_ALL` | computed `transition-property: all` with a duration above 0 | first |
| gradient-text | `DK_GRADIENT_TEXT` | text clipped to a gradient background; each stop composited over the solid colour behind it, the weakest stop against the WCAG ratio (3:1 for large text, 4.5:1 otherwise) | every |
| glass-contrast | `DK_GLASS_NO_FALLBACK` | text over a `backdrop-filter` panel, worst case: black or white content beneath the panel's own background; text behind an opaque layer (alpha 0.85 or more) is skipped. Then `prefers-reduced-transparency: reduce` is emulated (Chromium CDP, always reset before the next route) and the detail counts the panels that change | every |
| radius-scale | `DK_RADIUS_SCALE_DRIFT` | distinct rendered corner radii, each value once per element; an organic shape (elliptical corners that differ) counts once, as its four corners together; `0px`, percentages and pills (999px and up) ignored; 4 or more fails, as in the static rule | first |
| shadow-scale | `DK_SHADOW_SCALE_DRIFT` | distinct rendered `box-shadow` values; 4 or more fails | first |

A gradient, a shadow, a radius or a translucent panel is never a defect by itself: the checks fail on contrast, on transitions that animate every property, and on scales that drift. When there is nothing to measure (no gradient text, no panel with text, or an image or gradient behind the text) gradient-text and glass-contrast say `n/a`, not `pass`. The glass check is a worst case, not a measurement of what passes beneath; a pass there is strong, a fail is a lead. The checks run in the page's JavaScript: a page that overrides `getComputedStyle` can forge its own results, so they are as trustworthy as the dev server.

`DK_RAW_COLOR`, `DK_IMPORTANT` and `DK_GENERIC_COPY` stay static: the rendered page cannot tell a raw colour from a token, an `!important` from a specific selector, or generic copy from deliberate copy.

Not built: contrast over background images, glass contrast against the real content beneath, spacing-scale drift.
