#!/usr/bin/env python3
"""Read-only heuristic scan. No network, dependencies or application execution."""
import argparse, json, os, re, sys
from pathlib import Path
from collections import Counter

RULES = {
 'gradient': ('P3', 'Review decorative gradients', r'\b(?:bg-gradient-to-[\w-]+|bg-linear-to-[\w-]+|(?:linear|radial)-gradient\s*\()'),
 'large-radius': ('P3', 'Review oversized corner radii', r'\brounded-(?:2xl|3xl)\b|border-radius\s*:\s*(?:2[4-9]|[3-9]\d|\d{3,})px'),
 'heavy-shadow': ('P3', 'Review heavy elevation', r'\bshadow-(?:xl|2xl)\b'),
 'glass': ('P3', 'Review translucent material and contrast', r'\bbackdrop-blur(?:-[\w-]+)?\b|backdrop-filter\s*:'),
 'arbitrary-color': ('P2', 'Review hardcoded color against design tokens', r'\b(?:bg|text|border|ring|fill|stroke)-\[#[0-9a-fA-F]{3,8}\]|(?:color|background(?:-color)?|border-color)\s*:\s*#[0-9a-fA-F]{3,8}\b'),
 'tiny-text': ('P2', 'Check legibility of very small text', r'\btext-\[(?:[1-9]|10)px\]|font-size\s*:\s*(?:[1-9]|10)px\b'),
 'focus-removal': ('P1', 'Verify replacement visible keyboard focus', r'\b(?:focus:|focus-visible:)?outline-none\b|outline\s*:\s*(?:none|0)(?=\s*[;}]|\s*$)'),
 'motion': ('P2', 'Verify reduced-motion behavior', r'\banimate-(?:spin|bounce|pulse|ping)\b|\banimation\s*:[^;\n]*\binfinite\b'),
 'fixed-width': ('P2', 'Check narrow viewport overflow', r'\b(?:min-w|w)-\[(?:[4-9]\d{2}|\d{4,})px\]|(?:min-)?width\s*:\s*(?:[4-9]\d{2}|\d{4,})px\b'),
 'transition-all': ('P3', 'Prefer targeted transitions where practical', r'\btransition-all\b|transition\s*:\s*all\b'),
 'generic-copy': ('P3', 'Review generic marketing copy in context', r'\b(?:unlock your potential|seamless experience|supercharge your workflow|take your .{1,35} to the next level)\b'),
 'important': ('P3', 'Review CSS specificity override', r'!important\b'),
}
EXT={'.css','.scss','.sass','.less','.html','.jsx','.tsx','.vue','.svelte','.astro'}
SKIP={'.git','node_modules','dist','build','.next','.nuxt','coverage','vendor','.ipaud','.venv','out','storybook-static'}

def scan(root, max_bytes=1000000, disabled=(), excludes=()):
    findings=[]; skipped=Counter(); files=0
    compiled={k:(sev,msg,re.compile(pat,re.I)) for k,(sev,msg,pat) in RULES.items() if k not in disabled}
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:]=sorted(d for d in dirs if d not in SKIP and not d.startswith('.') and not (Path(folder)/d).is_symlink())
        for name in sorted(names):
            p=Path(folder)/name; rel=p.relative_to(root).as_posix()
            if p.suffix.lower() not in EXT or name.endswith(('.min.css','.d.ts')): continue
            if any(Path(rel).match(x) for x in excludes): skipped['excluded']+=1; continue
            if p.is_symlink(): skipped['symlink']+=1; continue
            try:
                if p.stat().st_size>max_bytes: skipped['oversize']+=1; continue
                source=p.read_text(encoding='utf-8')
            except (OSError,UnicodeError): skipped['unreadable']+=1; continue
            files+=1
            for i,line in enumerate(source.splitlines(),1):
                for rule,(sev,msg,rx) in compiled.items():
                    matches=list(rx.finditer(line))
                    if matches: findings.append({'rule':rule,'severity':sev,'message':msg,'file':rel,'line':i,'occurrences':len(matches)})
    findings.sort(key=lambda f:(f['severity'],f['file'],f['line'],f['rule']))
    return {'schema_version':1,'files_scanned':files,'skipped':dict(skipped),'counts':dict(Counter(f['rule'] for f in findings)),'findings':findings,'limitations':'Heuristic text matches, not confirmed defects. No rendered UI, contrast, UX or accessibility verification. Comments and dead code may match.'}

def markdown(result):
    lines=['# IPAUD static design audit','',f"Files scanned: {result['files_scanned']} · Signals: {len(result['findings'])}", '',result['limitations'],'','| Rule | Signals |','|---|---:|']
    lines += [f'| {k} | {v} |' for k,v in sorted(result['counts'].items())]
    lines += ['', '## Findings','']
    for f in result['findings']:
        loc=json.dumps(f['file'],ensure_ascii=False).replace('`','\\u0060')
        lines.append(f"- {f['severity']} · `{loc}:{f['line']}` · {f['rule']} — {f['message']} ({f['occurrences']} matches)")
    return '\n'.join(lines)+'\n'

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('root',type=Path); p.add_argument('--format',choices=['json','markdown'],default='markdown'); p.add_argument('--disable',action='append',choices=RULES,default=[]); p.add_argument('--exclude',action='append',default=[]); p.add_argument('--max-bytes',type=int,default=1000000); p.add_argument('--fail-on',choices=['P1','P2','P3']); a=p.parse_args()
    if not a.root.is_dir() or a.max_bytes<1: p.error('root must be a directory and max-bytes positive')
    r=scan(a.root.resolve(),a.max_bytes,a.disable,a.exclude); print(json.dumps(r,indent=2,ensure_ascii=False) if a.format=='json' else markdown(r),end='\n'); return int(bool(a.fail_on and any(f['severity']<=a.fail_on for f in r['findings'])))
if __name__=='__main__': sys.exit(main())
