# -*- coding: utf-8 -*-
import os, re

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')

target_files = ['index-CfpiNiXc.js', 'index-Bbk-YOou.js', 'useAgentConfig-C5M2PK0z.js']

for fname in target_files:
    full = os.path.join(assets_dir, fname)
    if not os.path.exists(full):
        print(f'MISSING: {fname}')
        continue
    
    with open(full, 'r', encoding='utf-8', errors='ignore') as fh:
        content = fh.read()
    
    print(f'\n=== {fname} ({len(content)} chars) ===')
    
    # Find all occurrences of remelight with surrounding context
    for m in re.finditer(r'.{0,80}remelight.{0,80}', content):
        print(f'  remelight context: ...{m.group()}...')
    
    # Find all occurrences of adbpg with surrounding context
    for m in re.finditer(r'.{0,80}adbpg.{0,80}', content):
        print(f'  adbpg context: ...{m.group()}...')
    
    # Find patterns like ["remelight", "adbpg"] or {value:"remelight",label:...}
    for m in re.finditer(r'["\']remelight["\'].{0,200}', content):
        print(f'  remelight+200: ...{m.group()}...')
    
    print()
