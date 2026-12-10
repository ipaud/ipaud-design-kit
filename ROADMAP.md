# Design Kit roadmap

Last reviewed: 2026-12-10.

## Now (0.4.0, local branch `feat/akos-bridge`)

- AKOS bridge and standalone runner; all 12 v0.2 rules ported to the AKOS contract; 35 benchmark cases; design profiles contract.
- Waiting on: review, then release of the AKOS branch `feat/external-rule-roots` (akos mode needs it).

## Next

- Real-project evidence for `DK_GRADIENT_TEXT` and `DK_GENERIC_COPY` (no hits yet outside the corpus).
- Choose a license (blocks any sharing).
- CI for the Kit: unit tests, `validate.py`, parity and parser-equivalence tests against a pinned AKOS.

## Later

- Design Lab phase 1: Audit Viewer over scan JSON and AKOS history.
- Playwright capture (user-installed): rendered focus, contrast over glass, reduced-motion emulation. This is where the Level B rules get their Level A confirmations.
- Token model and exporters (DESIGN.md, CSS variables).

## Won't do now

- New AKOS knowledge packs for design (rejected at the AKOS source intake gate; preference lives in Level 0 and in design profiles).
- Auto-installing AKOS, Playwright or any MCP server.
