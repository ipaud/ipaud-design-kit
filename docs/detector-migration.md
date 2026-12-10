# Detector migration: v0.2 regex rules → AKOS-contract rules

v0.2 had 12 rules in one regex table. v0.3 ports five to the AKOS rule contract and plans the rest. Severity map used when porting: P1 → HIGH, P2 → MEDIUM, P3 → LOW; Level B rules are capped at MEDIUM (AKOS contract).

## Principle

A gradient, a shadow, a large radius or a translucent surface is a design choice, not a defect. A detector may flag the *risk that comes with* a choice (unverifiable contrast, missing fallback, motion without a reduced-motion path), never the choice itself. Whether a choice fits is judged by the reviewer against `DESIGN.md` and the design profile.

## Ported in 0.3

| v0.2 | v0.3 rule | Level | Severity | Confidence | What changed |
|---|---|---|---|---|---|
| focus-removal (P1) | `DK_FOCUS_OUTLINE_REMOVED` | B | MEDIUM | Moderate (Low next to a global `:focus-visible` rule or on an overlay container) | Fires only when no replacement focus style is near: same class list (±3 lines), same `:focus` block, `:focus:not(:focus-visible)`, roving-focus highlight. Skips `[&_…]:` descendant variants. Catches Tailwind v4 `outline-hidden`. |
| tiny-text (P2) | `DK_TINY_TEXT` | B | LOW, MEDIUM at ≤10px | Moderate | Threshold 12px; rem counted at 16px; `font-size: 0` ignored. |
| motion (P2) | `DK_MOTION_NO_REDUCED_MOTION` | B | MEDIUM; LOW for spin and pulse | Moderate | Cross-file: one `prefers-reduced-motion`, `motion-reduce:`/`motion-safe:` or reduced-motion hook anywhere clears the scan. Also scans `.js/.ts/.mjs` for the guard. |
| transition-all (P3) | `DK_TRANSITION_ALL` | A | LOW | High | Adds `transition-property: all`; ignores comments and look-alike classes. |
| glass (P3) | `DK_GLASS_NO_FALLBACK` | B | LOW | Low | No longer flags blur itself: only blur on a background under 85% opacity with no `@supports`, `supports-[…]` variant or `prefers-reduced-transparency`. |

Each has a registry (`rules/design/*.yaml`), a detector, positive / near-miss / edge benchmark cases, unit tests, and raises instead of returning a clean result on unreadable input.

## Planned (not in 0.3)

| v0.2 | Plan | Why |
|---|---|---|
| gradient | Narrow to **gradient text** (`bg-clip-text` / `background-clip: text` + gradient). Level B, LOW. | Text over a gradient is the one case where contrast cannot be checked statically. A gradient background alone is direction. |
| large-radius | Replace with **radius-scale drift**: more than N distinct literal radii outside tokens. Level B, LOW. | One large radius is a choice; many unrelated radii are inconsistency (Refactoring UI scale rule). |
| heavy-shadow | **Drop.** Leave to the frontend lens with the design profile's `depth` axis. | Purely aesthetic; no text-level risk to detect. |
| arbitrary-color | Narrow to **literal colours outside token definitions** (skip `--token: #hex` lines and theme files). Level B, LOW. | v0.2 flagged the token definitions themselves. |
| fixed-width | Fix the `max-width` bug, then narrow to literal widths ≥ 400px with no `max-width`/responsive variant nearby. Level B, MEDIUM. | v0.2 matched `max-width`, which prevents overflow. |
| generic-copy | **Drop as a detector.** Hand to the AKOS copy lens (`akos-copy-reviewer`). | A phrase list goes stale and judges tone without context. |
| important | Level A, LOW, or drop after a real-project run shows whether it carries signal. | Often legitimate (utilities, third-party overrides). |

## Real-project run (authoring step 6)

Run read-only, in akos mode, on two local Tailwind + shadcn/Radix projects (names withheld: this repo may be published). Counting each source file once, findings went from 71 to 60 after fixing the false-positive classes the run exposed. The numbers are a snapshot, not a precision claim; most remaining findings are LOW (small text, `transition-all` in generated UI components) or real (looping landing-page animation with no reduced-motion path).

| Class found | Fix |
|---|---|
| `[&_.recharts-layer]:outline-none` flagged | skip descendant variants |
| `bg-card/95 backdrop-blur`, `rgba(…, .88)` + blur flagged | near-opaque background (≥ 85%) is its own fallback |
| cmdk item with `data-[selected=true]:bg-accent` flagged | roving-focus highlight counts as a replacement |
| Radix overlay containers flagged at Moderate | Low confidence on `data-[state=…]` / `data-open:` containers |
| skeleton `animate-pulse` at MEDIUM | LOW, like spinners |

Also found: a copied git worktree inside a hidden folder doubled every finding (AKOS does not prune hidden folders), and three large repositories exceeded AKOS's 10,000-file budget and failed closed (exit 1). Scan `src/` in those cases. Both are listed in [risks.md](risks.md).
