# -*- coding: utf-8 -*-
import os

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')
print('Assets dir:', assets_dir)
print('Exists:', os.path.exists(assets_dir))

if os.path.exists(assets_dir):
    files = [f for f in os.listdir(assets_dir) if f.endswith('.js')]
    print(f'JS files ({len(files)}):')
    for f in files:
        full = os.path.join(assets_dir, f)
        print(f'  {f} ({os.path.getsize(full)} bytes)')
    print()

    # Search for pcmg_graph in all JS files
    for f in files:
        full = os.path.join(assets_dir, f)
        with open(full, 'r', encoding='utf-8', errors='ignore') as fh:
            content = fh.read()
        if 'pcmg_graph' in content:
            print(f'FOUND pcmg_graph in: {f}')
        else:
            print(f'NOT found pcmg_graph in: {f}')
    
    print()
    # Also search for memory backend options patterns
    for f in files:
        full = os.path.join(assets_dir, f)
        with open(full, 'r', encoding='utf-8', errors='ignore') as fh:
            content = fh.read()
        if 'remelight' in content or 'adbpg' in content:
            print(f'Found remelight/adbpg in: {f}')
