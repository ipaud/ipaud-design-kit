# Design Lab: target architecture (not built)

A local-only app for working on a project's design system with evidence. Nothing here is implemented in 0.3; this fixes the boundaries so later phases do not invent a second engine.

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

1. Audit Viewer (reads existing JSON; no new capability, proves the shell).
2. Token model + CSS variables exporter + DESIGN.md exporter.
3. Playwright capture → Visual Regression and Component Lab.
4. Style Comparator and Motion Lab.

Playwright is installed only by the user (`npx playwright install` with approval); the Lab detects it and degrades to "visual verification pending" without it.
