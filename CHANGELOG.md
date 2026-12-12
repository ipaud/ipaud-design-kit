# Changelog

All notable changes to the IPAUD Design Kit. Format follows [Keep a Changelog](https://keepachangelog.com/);
versions follow semver. 0.3.0 to 0.14.0 were built on one local branch before the first publication.

## [Unreleased]

### Fixed

- `scan.py` exited 2 on a usage error (a missing target, a bad `--fail-on` value), the code for a blocking finding, so a CI gate read a typo as a finding. Usage errors now exit 1, as documented and as AKOS does.

### Documentation

- README rewritten for people new to the Kit, in English (`README.md`) and Spanish (`README.es.md`): install, first run, skills, rules, Design Lab views and render checks, what the Kit never does, development. Per-version detail stays in this changelog.

## [0.23.0] — 2026-12-12

### Added

- Elements of pages, a component harness for projects without Storybook: the Visual tab's third choice takes `route selector` lines (`/ header nav`), up to 30. The first element each selector matches is shot on its own box and only it is checked: the render checks read the element and what is inside it, its controls are focused one by one (after one Tab) and hovered, and reduced motion counts only its animations. Runs and baseline live in `.ipaud/lab/elements/`, apart from pages and stories. An element rendered after the load event gets up to 5 s to appear; a selector with no match, or whose first match has no size, is a shot error; one with several matches is noted; an element taller than 8,000 px is clipped like a page. Keyboard traps and Tab order stay page checks. API: `/api/elements`, `/api/elements/capture`, runs, images, approve.

### Fixed

- Lazy images (`loading="lazy"`) far below the fold were shot as empty boxes, or not, depending on timing, so two captures of an unchanged page could differ. Every capture now loads and decodes the page's images first (at most 3 s).

## [0.22.0] — 2026-12-11

From the first full run on a real project (a Next.js site). Each fix has a synthetic reproduction in the tests.

### Fixed

- `text-contrast` judged almost nothing on a page with a textured background. A gradient layer that paints under 5% of its tile (a dot grid, a thin margin rule) is now texture and left out; text over gradients is judged when it passes, or fails, against every colour that may be behind it (each stop and the blend halfway between stops), and an opaque gradient that repeats on both axes hides the colour under it (white text on a dark gradient hero is now judged). The detail breaks the not-judged count down by reason.
- Content revealed on scroll was read while still hidden (`opacity: 0`). A page with hidden content below the fold is scrolled through once, half a viewport at a time (at most 3 s), back to where they were, before they are read, and finite animations get up to 1.5 s more to end.
- Contrast ratios were rounded, so 2.99:1 read "3.0:1 (needs 3:1)". They are now floored to one decimal.
- `keyboard-trap` gave `n/a` on ordinary pages with more than 25 Tab stops; the walk now goes up to 60.
- `tiny-text` counted visually hidden text (`sr-only` skip links).
- `radius-scale` counted an organic shape (four elliptical corners) as four radii; it now counts once.
- A route the dev server answered with HTTP 404 was captured and judged as a page; any status of 400 or above (a login wall's 401 or 403 too) is now a capture error.
- `scan.py` said "no AKOS found" when AKOS was there but could not start (an old Python on `PATH`, a crash, an old AKOS). It now names AKOS and says why: in akos mode as the error, in auto mode in the note before falling back to standalone.

### Documented

- Capture through the host the dev server prints: Next.js blocks its development resources for other origins, so a page captured through `127.0.0.1` when the server printed `localhost` never hydrates.

## [0.21.0] — 2026-12-11

### Added

- `keyboard-trap` render check (WCAG 2.1.2 No Keyboard Trap, level A), in the Tab walk (widest viewport, first theme): Tab past a page's last element lands on `<body>`, so a walk that meets an element again first is caught in a loop. Escape is then pressed: a loop that lets go (focus back on `<body>` or on an element before the loop, as a dialog that keeps focus on purpose does) passes; one that holds on fails, listed as `button.in1 (loop of 2)`. A walk that reaches neither within 25 Tab stops (60 since 0.22) is `n/a`. Pages and stories, Lab only (no static rule).

### Fixed

- The Tab walk follows focus into open shadow roots and same-origin frames. Before, `document.activeElement` (the host or the `<iframe>`) was read while focus moved inside, so `focus-visible` reported an `iframe` with no visible change; those inner stops are now counted apart and not read, and a cross-origin frame is skipped.

## [0.20.0] — 2026-12-11

### Added

- `text-spacing` render check (WCAG 1.4.12 Text Spacing, AA), at the narrowest viewport in the first theme: the criterion's spacing (line height 1.5, paragraph spacing 2em, letter spacing 0.12em, word spacing 0.16em) is forced through a constructed stylesheet, and every container that clips text (`overflow: hidden` or `clip`, line clamp) is read before and after. One that cuts text that fitted before fails; one already cutting it is counted, not failed. The override is removed afterwards and the check says so if it could not be; a page that does not take it gets `n/a`. Pages and stories, Lab only (no static rule).

## [0.19.0] — 2026-12-11

### Added

- `text-contrast` render check (WCAG 1.4.3 Contrast (Minimum), AA), at the widest viewport in every theme: every visible element with text of its own is measured at rest, its text colour over its own background composited on what is behind it; 4.5:1, or 3:1 for large text. Failures are grouped by element and ratio, worst first (`p.muted 2.8:1 (needs 4.5:1) x2`). Gradient-filled or transparent text (left to `gradient-text`), text over an image or gradient or overlapping something painted that is not its ancestor (a hero title over a photo), text with a shadow, text faded by opacity, and disabled controls and their text are not judged; visually hidden text is not counted. Up to 5,000 text elements and 5 s a page. Pages and stories, Lab only (no static rule).

## [0.18.0] — 2026-12-11

### Added

- `target-size` render check (WCAG 2.5.8 Target Size (Minimum), AA), at the narrowest viewport in the first theme: each visible pointer target (links, buttons, form fields, focusable `[tabindex]`) must be at least 24x24 CSS px, or a 24px circle centred on it must meet no other target and no other undersized target's circle. A control's `<label>`s add to its target. Links inside a sentence (a block with text of its own, so not a row of footer links) and browser-drawn checkboxes and radios are exempt; disabled (also through a `fieldset`), `pointer-events: none`, visually hidden and off-page targets are not measured. Pages and stories, Lab only (no static rule).

## [0.17.0] — 2026-12-11

### Added

- `focus-obscured` render check (WCAG 2.4.11 Focus Not Obscured, AA): during the Tab walk each focused element is hit-tested at nine points; it fails when other content that paints something (a sticky header, a cookie bar) covers all of them. Partly hidden elements and elements outside the viewport when focused (closed drawers) are counted, not failed; invisible click-catchers (in any colour syntax), the element's own label, and transparent, visually hidden (`sr-only`) or `pointer-events: none` controls are not counted against it. Measured after smooth scrolling stops. Pages and stories, Lab only (no static rule).

## [0.16.0] — 2026-12-11

### Added

- Page captures measure `state-contrast` too: every visible control of a page is hovered in turn (up to 20, at the widest viewport, in every theme) and its text contrast read once its own transitions end; the Tab walk reads each focused element's text contrast (first theme). One summed check per page and state, with each failing hovered control's resting contrast beside it. Lab only, no static rule. Stories keep their per-control state shots.

### Changed

- Controls with no id or class are labelled by their text in check items (`a "Pricing"` rather than a bare `a`).

## [0.15.0] — 2026-12-11

### Added

- `focus-contrast` render check: what focus adds to each element reached with Tab (an outline, else a box-shadow ring) against what is behind it, 3:1 (WCAG 1.4.11). Resting rings, the browser's default ring and soft shadows are not measurable, never a pass. Pages and stories; feeds the evidence for `DK_FOCUS_OUTLINE_REMOVED`.
- `state-contrast` render check: a story control's text contrast when hovered and focused, next to its resting contrast (WCAG 1.4.3); disabled or faded controls are not judged. Lab only: no static rule to tie it to.

## [0.14.0] — 2026-12-11

First public release, under the MIT license.

### Added

- Component Lab: Storybook theme globals, an args variant of each story, keyboard-focus and hover shots.

## [0.13.0]

### Added

- Story runs feed the rendered evidence: a failing story ties to its component's files by name.

## [0.12.0]

### Added

- Component Lab: the Visual tab captures stories from the project's running Storybook, with their own baseline.

## [0.11.0]

### Added

- Token export follows the project's dark convention and can write a Tailwind v3 theme extension.

## [0.10.0]

### Added

- `scan.py --evidence` hands the Lab's rendered evidence to AKOS (`akos rules run --evidence`), attached as `observed`.

## [0.9.0]

### Added

- Render checks for transition-all, gradient text, glass contrast with reduced transparency, radius and shadow scales.
- CI: `scripts/check.sh` in a standalone job and a full job (AKOS pinned by commit, Playwright by lockfile).

## [0.8.0]

### Added

- Rendered evidence: render checks and the motion comparison tied to static findings (`.ipaud/lab/evidence.json`).

## [0.7.0]

### Added

- Motion Lab and Style Comparator.

## [0.6.0]

### Added

- Capture with the project's own Playwright, render checks for floor rules, visual regression against an approved baseline.

## [0.5.0]

### Added

- Design Lab: Audit Viewer, AKOS review history and Tokens Studio with `tokens.css` / `DESIGN.md` exports.

## [0.4.0]

### Changed

- The remaining seven v0.2 detectors ported to the AKOS rule contract (12 in all), with benchmark cases.

## [0.3.0]

### Added

- Design detectors follow the AKOS rule contract: AKOS runs them with `--rules-root` when it is installed, a standalone runner otherwise.
- Design profiles contract and AKOS-format benchmark corpus.

## [0.2.0]

- Baseline: skills, agents, profiles, templates and a regex scanner.
