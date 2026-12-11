#!/usr/bin/env python3
"""Structure check for the Kit: manifest, skills, agents, profiles, templates,
rule root, rules and benchmark manifest. Not a substitute for the tests."""
from pathlib import Path
import json
import re
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "scripts"))
from standalone import load_rules, parse_registry  # noqa: E402

AXES = {
    "density": {"low", "medium", "high"},
    "radius": {"none", "small", "medium", "large"},
    "depth": {"flat", "low", "medium", "high"},
    "material": {"opaque", "translucent-optional", "translucent"},
    "motion": {"minimal", "subtle", "expressive"},
    "type": {"system", "editorial", "brand"},
    "color": {"neutral", "neutral-dark", "brand-accent", "content-led"},
}
# Safety-floor rules: a visual direction can never mark them as intended.
FLOOR_RULES = {"DK_FOCUS_OUTLINE_REMOVED", "DK_TINY_TEXT", "DK_MOTION_NO_REDUCED_MOTION", "DK_FIXED_WIDTH_OVERFLOW"}

manifest = json.loads((root / ".claude-plugin/plugin.json").read_text())
assert manifest["name"] == "ipaud-design-kit"
market = json.loads((root / ".claude-plugin/marketplace.json").read_text())
assert [(p["name"], p["version"]) for p in market["plugins"]] == [(manifest["name"], manifest["version"])], "marketplace.json"
assert market["version"] == manifest["version"] and manifest["license"] == "MIT", "marketplace.json"
assert (root / "LICENSE").read_text().startswith("MIT License"), "LICENSE"
assert (root / "CHANGELOG.md").read_text().count(f"## [{manifest['version']}]") == 1, "CHANGELOG.md"
skills = list((root / "skills").glob("*/SKILL.md"))
agents = list((root / "agents").glob("*.md"))
for f in skills + agents:
    s = f.read_text()
    name = f.parent.name if f.name == "SKILL.md" else f.stem
    assert s.startswith("---\n") and re.search(r"^name: " + re.escape(name) + r"$", s, re.M), f
    assert re.search(r"^description: .+", s, re.M), f
assert len(skills) == 11 and len(agents) == 4

rules = load_rules()
rule_ids = {r["id"] for r in rules}
assert len(rules) == 12 and all((root / r["detector"]).is_file() for r in rules)
root_manifest = parse_registry((root / "rule-root.yaml").read_text())
assert root_manifest == {"schema_version": 1, "name": "ipaud-design-kit", "id_prefix": "DK_", "akos_rule_contract": 1}
assert all(i.startswith("DK_") for i in rule_ids)

profiles = sorted((root / "profiles").glob("*.md"))
assert len(profiles) == 8
for f in profiles:
    head = f.read_text().split("---\n")
    assert head[0] == "" and len(head) >= 3, f"{f.name}: missing frontmatter"
    p = parse_registry(head[1])
    assert set(p) == {"schema_version", "id", "name", "best_for", "axes", "intended_signals"}, f.name
    assert p["schema_version"] == 1 and p["id"] == f.stem, f.name
    assert set(p["axes"]) == set(AXES) and all(p["axes"][k] in AXES[k] for k in AXES), f.name
    assert set(p["intended_signals"]) <= rule_ids - FLOOR_RULES, f"{f.name}: intended_signals may not list floor rules"

for name in ["server.py", "tokens.py", "visual.py", "motion.py", "compare.py", "evidence.py", "components.py", "capture.mjs", "web/index.html", "web/app.js", "web/app.css"]:
    assert (root / "lab" / name).is_file(), f"lab/{name} missing"
for name in ["DESIGN.md", "CLAUDE.md", "AUDIT.md"]:
    assert (root / "templates" / name).is_file()
cases = re.findall(r"path: (cases/\S+)", (root / "benchmarks/manifest.yaml").read_text())
assert len(cases) >= 15 and all((root / "benchmarks" / c / "expected.yaml").is_file() for c in cases)
print(f"OK: v{manifest['version']}, {len(skills)} skills, {len(agents)} agents, {len(profiles)} profiles, "
      f"{len(rules)} rules, {len(cases)} benchmark cases, 3 templates")
