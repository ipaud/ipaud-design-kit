# Gap matrix: AKOS + Design Kit vs. public design tooling

Checked 2026-12-10 from each project's public repository (links only; no text copied, nothing installed or run). "Exec" means it ships executable checks, not only prose.

## What each tool is

| Tool | Kind | Exec | License | Core capability |
|---|---|---|---|---|
| [Impeccable](https://github.com/pbakaus/impeccable) | skill + plugin, CLI, MCP, editor hook | yes (deterministic anti-slop detector, source or rendered URL, JSON/SARIF) | Apache-2.0 | anti-slop detection, critique/audit scoring, DESIGN.md and token extraction |
| [UI UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | skill + CSV knowledge base + CLI | yes (search and design-system generator) | MIT | style/palette/font recommendations, design-system file per project |
| [Anthropic Frontend Design](https://github.com/anthropics/skills) | prose skill / official plugin | no | Apache-2.0 | aesthetic direction and anti-slop prompting |
| [Taste Skill](https://github.com/Leonxlnx/taste-skill) | skill + plugin + asset kit | yes (copy linter, headless-browser consistency checks, screenshots) | MIT | art direction for marketing sites with a finish gate |
| [Emil Kowalski skills](https://github.com/emilkowalski/skills) | ~20 prose skills | eval harness only | MIT | motion and interaction craft, animation review |
| [Apple Design Skills](https://github.com/s1gmamale1/apple-design-skills) (canonical repo uncertain) | prose skills | no | unclear | Apple-style principles for the web, materials, motion |
| [Vercel Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines) via [agent-skills](https://github.com/vercel-labs/agent-skills) | prose review skill | no | MIT (stated) | 100+ UI rules reviewed by the model, `file:line` output |
| [Playwright MCP](https://github.com/microsoft/playwright-mcp) | MCP server | yes (browser automation) | Apache-2.0 | navigation, accessibility snapshots, screenshots, media emulation |
| [Awesome DESIGN.md](https://github.com/VoltAgent/awesome-design-md) | curated list | no | MIT | DESIGN.md format examples from real brands |

## Capability by capability

D = duplicated by us, C = complementary (we should defer to or integrate with it), G = gap on our side.

| Capability | AKOS + Kit 0.3 | Who else has it | Verdict |
|---|---|---|---|
| Doctrine with authority levels and a safety floor | AKOS core, packs (WCAG, Refactoring UI, Apple HIG, NN/g, Krug…) | none of the nine | **ours**; nobody else ranks sources |
| Review pipeline with severity, confidence, coverage, decision, history | AKOS | Impeccable (critique/audit scores), Vercel (findings list) | **ours**; keep AKOS as the single verdict |
| Deterministic static detectors with evidence | 12 Kit rules (AKOS contract) + 10 AKOS rules | Impeccable (large rule set, SARIF), Taste (copy linter) | **D/C**: do not race Impeccable on rule count; keep a small, honest, benchmarked set tied to AKOS doctrine |
| Rendered-page checks (focus, contrast over glass, reduced motion) | none (prose only) | Impeccable (rendered URL), Taste (headless Chrome), Playwright MCP | **G**: plan via user-installed Playwright (Design Lab phase 3) |
| SARIF / CI annotations | JSON + exit codes | Impeccable | **G**, small: SARIF writer from AKOS JSON when CI needs it |
| Aesthetic direction prompts | Kit skills (`redesign`, `deslop`, `apple`), AKOS Level 0 anti-template stance | Frontend Design, Taste, Impeccable steering | **C**: Kit says "one primary direction skill at a time"; keep ours thin |
| Visual direction as data | Kit design profiles v1 (axes, intended signals) | UI UX Pro Max (design-system file), Taste (palette/font by page kind) | **C**: our profiles constrain review; theirs generate. Different job |
| DESIGN.md | template + `design_profile:` key | Impeccable (`document`), Awesome DESIGN.md (format examples), UI UX Pro Max (MASTER.md) | **C**: align our template's sections with the common DESIGN.md format before the exporter is built |
| Tokens extraction / export | none | Impeccable (`extract`), UI UX Pro Max | **G**: Design Lab phase 2 |
| Motion craft | AKOS packs touch motion; Kit `motion` skill (prose); `DK_MOTION_NO_REDUCED_MOTION`, `DK_TRANSITION_ALL` | Emil Kowalski skills (deep), Vercel rules | **C**: defer to Emil's guidance for craft; we keep only checks with an accessibility or performance reason |
| Apple-style direction | AKOS `ux/apple-hig` pack (L1, platform owner), 5 Kit profiles | Apple Design Skills, Emil's `apple-design` | **C**: ours is sourced from the platform owner; theirs are community (L4) and cannot be a pack source |
| Copy quality | AKOS `content/ux-writing`, copy lens | Taste copy linter, Vercel copy rules | **D**: `DK_GENERIC_COPY` only catches placeholders and a few stock phrases (LOW, Low); tone and clarity stay with the AKOS copy lens |
| Visual regression | none | none of the nine ships diffing | **G** for everyone: Design Lab phase 3 |
| Multi-tool distribution (Codex, Cursor…) | AKOS: Claude Code, Codex, templates; Kit: Claude Code only | Impeccable (~20 tools) | low priority until the Claude Code plugin has users |

## What this changes

- Nothing here passes the AKOS source intake gate as a new pack: the tools are Level 4 community sources or tooling, and AKOS already has the platform-owner and book sources (WCAG, Apple HIG, Refactoring UI). They stay pointers in `references/integrations.md`.
- The Kit's distinct value is the **bridge**: design checks that land in AKOS's single, evidence-graded verdict. Breadth of rules or art direction is better borrowed than rebuilt.
- Biggest real gap: rendered-page verification. It decides whether the Level B rules can ever be confirmed.
