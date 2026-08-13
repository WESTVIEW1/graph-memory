# -*- coding: utf-8 -*-
import os, re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')

target_files = ['index-CfpiNiXc.js', 'index-Bbk-YOou.js', 'useAgentConfig-C5M2PK0z.js']

for fname in target_files:
    full = os.path.join(assets_dir, fname)
    if not os.path.exists(full):
        print(f'MISSING: {fname}')
        continue
    
    with open(full, 'r', encoding='utf-8', errors='replace') as fh:
        content = fh.read()
    
    print(f'\n=== {fname} ({len(content)} chars) ===')
    
    # Find patterns defining the backend options: array of objects with label/value
    # Look for patterns like [{value:"remelight",label:"Remelight"},{value:"adbpg",label:"ADBPG"}]
    # or ["remelight","adbpg"]
    for m in re.finditer(r'\{.{0,50}"(?:value|label)".{0,100}"remelight".{0,200}', content):
        print(f'  OPTIONS: ...{m.group()[:400]}...')
    
    # Also search for value:none or label:None patterns near backend
    for m in re.finditer(r'(?:value|label):.{0,10}"(?:none|None|remelight|adbpg)".{0,200}', content):
        ctx = m.group()[:300]
        if 'remelight' in ctx or 'adbpg' in ctx or ('none' in ctx and ('back' in ctx.lower() or 'memor' in ctx.lower())):
            print(f'  VAL/LABEL: ...{ctx}...')
    
    # Find the complete tooltip and surrounding code
    idx = content.find('memoryManagerBackendTooltip')
    if idx >= 0:
        snippet = content[max(0,idx-100):idx+200]
        print(f'  TOOLTIP area: ...{snippet[:280]}...')
    
    print()
