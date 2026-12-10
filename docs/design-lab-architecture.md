# Design Lab: architecture

A local-only app for working on a project's design system with evidence. 0.5 builds the first two phases (Audit Viewer, token model and exporters) in `lab/`; the rest is still a plan, and these boundaries keep later phases from inventing a second engine.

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
3. Playwright capture → Visual Regression and Component Lab.
4. Style Comparator and Motion Lab.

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

- `tokens.css`: `:root` for light, `.dark` for dark, grouped by role. Path chosen by the user, relative, `.css`, inside the project.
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
