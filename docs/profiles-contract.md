# Design profiles contract (v1)

A design profile is a **visual direction**: density, shape, depth, material, motion, type and colour. It is independent of AKOS reasoning profiles (Prototype, Startup MVP, Production…), which decide how strict a review is. The two never share a key:

| | Key | Lives in | Decides |
|---|---|---|---|
| AKOS reasoning profile | `profile:` | `.akos/config.md` | rigour, lens weights, severity mapping |
| Kit design profile | `design_profile:` | `DESIGN.md` frontmatter | visual direction a reviewer holds the UI to |

A design profile never relaxes accessibility, security or data integrity. It cannot mark a floor rule as intended, and `scripts/validate.py` refuses one that tries.

## File format

`profiles/<id>.md`, frontmatter then prose guidance:

```yaml
---
schema_version: 1
id: icloud-web                 # = file name
name: iCloud Web
best_for: Friendly consumer web app
axes:
  density: medium              # low | medium | high
  radius: large                # none | small | medium | large
  depth: medium                # flat | low | medium | high
  material: translucent-optional  # opaque | translucent-optional | translucent
  motion: subtle               # minimal | subtle | expressive
  type: system                 # system | editorial | brand
  color: neutral               # neutral | neutral-dark | brand-accent | content-led
intended_signals: ["DK_GLASS_NO_FALLBACK"]
---
```

`intended_signals` lists Kit rules whose findings follow from the direction. A reviewer reads such a finding as "verify the execution" (contrast, fallback), not "reconsider the choice". It may not contain the accessibility-floor rules `DK_FOCUS_OUTLINE_REMOVED`, `DK_TINY_TEXT`, `DK_MOTION_NO_REDUCED_MOTION` or `DK_FIXED_WIDTH_OVERFLOW`.

## Initial profiles

| id | density | radius | depth | material | motion | intended |
|---|---|---|---|---|---|---|
| apple-native | medium | small | low | translucent-optional | subtle | glass |
| apple-pro | high | small | flat | opaque | minimal | |
| apple-editorial | low | medium | low | opaque | subtle | |
| apple-data | high | small | flat | opaque | minimal | |
| icloud-web | medium | large | medium | translucent-optional | subtle | glass |
| modern-saas | medium | medium | low | opaque | subtle | |
| editorial | low | none | flat | opaque | minimal | |
| utilitarian | high | small | flat | opaque | minimal | |

Apple-named profiles describe a direction inspired by Apple's public Human Interface Guidelines. They use the system font stack and no Apple assets, fonts or trade dress.

## Precedence

1. Safety floor (AKOS constitution): never waived.
2. AKOS Level 0 personal rules (`design-language.md`), when AKOS is loaded.
3. The project's `DESIGN.md` (its decisions and exceptions).
4. The design profile named in `DESIGN.md`.
5. Optional third-party direction skills.

`.akos/config.md` may keep a one-line "Style direction" that points at `DESIGN.md`. The Kit never writes either file without the user's permission (`init` skill: merge only with permission).
