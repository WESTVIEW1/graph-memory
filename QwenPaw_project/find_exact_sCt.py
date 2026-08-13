# -*- coding: utf-8 -*-
import os, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')
full = os.path.join(assets_dir, 'index-CfpiNiXc.js')

with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

# Search for the exact sCt definition
# We know it ends with "...tabKey:\"adbpgMemory\"}}"
marker = 'tabKey:"adbpgMemory"'
idx = content.find(marker)
if idx >= 0:
    end_pos = idx + len(marker)
    # Go backwards to find sCt={
    for start in range(idx-200, idx):
        if content[start:start+4] == 'sCt=' or content[start:start+5] == ',sCt=':
            snippet = content[start:end_pos+5]
            print(f'FOUND sCt at offset {start}, length {len(snippet)}:')
            print(snippet)
            break
    else:
        # Print around the area
        print(f'Context around tabKey:"adbpgMemory":')
        print(content[max(0,idx-300):end_pos+50])

# Also search for the full pattern from find_backend_list2.py
idx2 = content.find('remeLightMemory')
if idx2 >= 0:
    print(f'\n=== 200 chars around remeLightMemory (pos {idx2}) ===')
    # Search backwards for the structure
    for i in range(200, 0, -1):
        if content[idx2-i] == '{' and content[idx2-i:idx2-i+4] != '{rem':
            print(content[idx2-i:idx2+150])
            break
