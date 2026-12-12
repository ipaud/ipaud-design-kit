# Design Kit roadmap

Last reviewed: 2026-12-12.

## Now (0.23.0, public at `ipaud/ipaud-design-kit`)

- AKOS bridge and standalone runner; all 12 v0.2 rules ported to the AKOS contract; 35 benchmark cases; design profiles contract.
- Design Lab phases 1-2: Audit Viewer (scan JSON, AKOS review history) and Tokens Studio with `tokens.css` / `DESIGN.md` exports (`lab/`).
- Design Lab phase 3: capture with the user's own Playwright, render checks for four floor rules, visual regression against an approved baseline.
- Rendered evidence: render checks and the motion comparison tied to static findings (`matched`, `reproduced`, `not_reproduced`, `untested`) in the Audit view and `.ipaud/lab/evidence.json`.
- Component Lab: the Visual tab captures Storybook stories (index from the user's running Storybook) with the same checks and regression, in their own baseline. Story runs feed the rendered evidence: a failing story ties to its component's files by name. Story captures can set the theme through a Storybook toolbar global, add an args variant of each story, and shoot keyboard focus and hover of each story's first control.
- Token export follows the project's dark convention (`.dark`, `[data-*="dark"]`, media query only) and can write a Tailwind v3 theme extension that points at the variables.
- AKOS reads the rendered evidence: `evidence.json` follows AKOS's external evidence contract and `scan.py --evidence` passes it to `akos rules run`, which attaches it as `observed` without re-scoring (AKOS 1.21.0, ADR 0002).
- Render checks for five more rules (transition-all, gradient-text, glass-contrast with reduced transparency, radius and shadow scales), feeding the same evidence file.
- CI: `scripts/check.sh` in two jobs, standalone (no AKOS, no Playwright) and full (AKOS pinned by commit, Playwright pinned by lockfile, no skipped tests allowed).
- Design Lab phase 4: Motion Lab (static inventory, curves, durations, rendered reduced-motion comparison) and Style Comparator (routes before and after token edits, in the browser only).
- Contrast in states: `focus-contrast` (what focus adds, 3:1) on pages and stories; `state-contrast` (text, 4.5:1) for story state shots and, since 0.16, summed per page for hover (every visible control, up to 20) and focus (the Tab walk); `focus-obscured` (WCAG 2.4.11) since 0.17; `target-size` (WCAG 2.5.8) since 0.18; `text-contrast` at rest (WCAG 1.4.3) since 0.19; `text-spacing` (WCAG 1.4.12) since 0.20; `keyboard-trap` (WCAG 2.1.2) since 0.21.
- Elements of pages (0.23): components of a project without Storybook, captured where they live by route and CSS selector, with element-only checks, shots and baseline.
- 0.22: first full run on a real project (a Next.js site); the defects it showed in the Lab and the bridge were fixed with synthetic reproductions in the tests.
- Needs AKOS 1.21.0 or later for akos mode and the evidence hand-off (released 2026-12-11; CI pins its commit).

## Next

- Real-project evidence for `DK_GRADIENT_TEXT` and `DK_GENERIC_COPY` (no hits yet outside the corpus).

## Later

- Component Lab, next: per-story args, play functions, focus-indicator area (WCAG 2.4.13), states that need a click (open menus, pressed); element runs in the rendered evidence. Comparing two design profiles once profiles carry token sets.
- Run the Component Lab against a real project's Storybook (tested on a simulated preview so far).

## Won't do now

- New AKOS knowledge packs for design (rejected at the AKOS source intake gate; preference lives in Level 0 and in design profiles).
- Auto-installing AKOS, Playwright or any MCP server.
