# Detector migration: v0.2 regex rules → AKOS-contract rules

v0.2 had 12 rules in one regex table. v0.3 ported five to the AKOS rule contract; v0.4 ports the other seven. All twelve are done. Severity map used when porting: P1 → HIGH, P2 → MEDIUM, P3 → LOW; Level B rules are capped at MEDIUM (AKOS contract).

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

## Ported in 0.4 (phase 2)

Two v0.2 rules were planned as "drop" because they flagged taste. They are ported as successors that flag a risk instead, so all twelve now have a contract rule.

| v0.2 | v0.4 rule | Level | Severity | Confidence | Fires when |
|---|---|---|---|---|---|
| gradient (P3) | `DK_GRADIENT_TEXT` | B | LOW | Moderate | gradient-filled transparent text with no solid colour fallback (`bg-clip-text text-transparent` + gradient, or a `background-clip: text` block with no solid `color`); skipped with `forced-colors:`/`@supports` handling |
| large-radius (P3) | `DK_RADIUS_SCALE_DRIFT` | B | LOW | Moderate | 4+ distinct literal radii across the scan (CSS literals, `rounded-[..]`); named steps, var(), 0 and pills ignored; one finding per file that introduces values |
| heavy-shadow (P3) | `DK_SHADOW_SCALE_DRIFT` | B | LOW | Moderate | 4+ distinct literal shadows across the scan; CSS and Tailwind spellings of one value count once; one finding per file |
| arbitrary-color (P2) | `DK_RAW_COLOR` | B | LOW | Moderate | literal colour in a colour property or `bg-[#..]`-style value; custom-property and `@theme` definitions never match; box-shadow colours left to the shadow rule; one finding per file listing the lines |
| fixed-width (P2) | `DK_FIXED_WIDTH_OVERFLOW` | B | MEDIUM | Moderate (Low on absolute/fixed decoration) | width/min-width ≥ 400px or 25rem with no `max-width`, no min-width query, no breakpoint variant, no `max-w-`, not inside a horizontal scroller. `max-width` and media-query headers no longer match (v0.2 bug) |
| generic-copy (P3) | `DK_GENERIC_COPY` | B | LOW, Low; placeholders MEDIUM, High | | placeholders (lorem ipsum, "Your Company", "John Doe"…) and a short stock-phrase list; input `placeholder` attributes skipped; one finding per line; the AKOS copy lens has the last word |
| important (P3) | `DK_IMPORTANT` | A | LOW | High | `!important` outside reduced-motion, contrast, forced-colors and print blocks, visually-hidden utilities and motion-off overrides (`animation: none !important`); one finding per file |

All twelve have registry, detector, positive / near-miss / edge benchmark cases and unit tests. Every rule skips minified or generated bundles (average line over 1,000 characters), which repeat the source at unreadable locations.

## Real-project run, phase 1 (authoring step 6)

Run read-only, in akos mode, on two local Tailwind + shadcn/Radix projects (names withheld: this repo may be published). Counting each source file once, findings went from 71 to 60 after fixing the false-positive classes the run exposed. The numbers are a snapshot, not a precision claim; most remaining findings are LOW (small text, `transition-all` in generated UI components) or real (looping landing-page animation with no reduced-motion path).

| Class found | Fix |
|---|---|
| `[&_.recharts-layer]:outline-none` flagged | skip descendant variants |
| `bg-card/95 backdrop-blur`, `rgba(…, .88)` + blur flagged | near-opaque background (≥ 85%) is its own fallback |
| cmdk item with `data-[selected=true]:bg-accent` flagged | roving-focus highlight counts as a replacement |
| Radix overlay containers flagged at Moderate | Low confidence on `data-[state=…]` / `data-open:` containers |
| skeleton `animate-pulse` at MEDIUM | LOW, like spinners |

Also found: a copied git worktree inside a hidden folder doubled every finding (AKOS does not prune hidden folders), and three large repositories exceeded AKOS's 10,000-file budget and failed closed (exit 1). Scan `src/` in those cases. Both are listed in [risks.md](risks.md).

## Real-project run, phase 2

Read-only, akos mode, four local projects: the two above, plus a single-file HTML document and a static-export site. The seven new rules first produced 405 findings. Fixing the noise below brought that to 37, with identical results in standalone mode.

| Class found | Fix |
|---|---|
| one finding per literal colour or `!important` (104 and 61 on single files) | one finding per file, lines listed in the detail |
| minified CSS and exported HTML under a build folder | skip minified/generated bundles in every rule |
| `animation: none !important` behind a data-attribute motion switch | motion-off override exempt, like reduced motion |
| wide tables and grids inside `overflow-x-auto` | skipped: the scroller is the fix |
| absolutely positioned decorative circles | Low confidence |
| 31 radius and 28 shadow findings in one document | drift grouped per file |

`DK_GRADIENT_TEXT` and `DK_GENERIC_COPY` produced no findings on these projects; they are covered by the corpus only so far.
