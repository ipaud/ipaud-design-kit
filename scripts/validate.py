from pathlib import Path
import json, re
root = Path(__file__).resolve().parents[1]
manifest = json.loads((root/'.claude-plugin/plugin.json').read_text())
assert manifest['name'] == 'ipaud-design-kit'
skills = list((root/'skills').glob('*/SKILL.md'))
agents = list((root/'agents').glob('*.md'))
for f in skills + agents:
    s = f.read_text()
    name = f.parent.name if f.name == 'SKILL.md' else f.stem
    assert s.startswith('---\n') and re.search(r'^name: '+re.escape(name)+r'$',s,re.M), f
    assert re.search(r'^description: .+',s,re.M), f
assert len(skills) == 11 and len(agents) == 4
assert len(list((root/'profiles').glob('*.md'))) == 8
for f in ['DESIGN.md','CLAUDE.md','AUDIT.md']:
    assert (root/'templates'/f).is_file()
print(f'OK: {len(skills)} skills, {len(agents)} agents, 8 profiles, 3 templates')
