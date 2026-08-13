# -*- coding: utf-8 -*-
import os, sys, io, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')
full = os.path.join(assets_dir, 'index-CfpiNiXc.js')

with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

# search for Jjt definition
idx = content.find('Jjt=')
if idx >= 0:
    snippet = content[idx:idx+300]
    print(f'=== Jjt at {idx} ===')
    print(snippet)

# search for what's exported as "r" (I) - find export declarations
# Look for export with r, x, etc
for m in re.finditer(r'}as r[,;]', content):
    idx = m.start()
    snippet = content[max(0,idx-200):idx+30]
    print(f'=== "as r" export at {idx} ===')
    print(snippet[:300])

# Find what variable is exported as r
for m in re.finditer(r'const (\w+)={remelight', content):
    print(f'=== remelight in const ===')
    print(content[m.start():m.start()+200])

# Also look for remelight:1 or remelight:!0 (truthy shorthand)
for m in re.finditer(r'remelight:\d', content):
    print(f'=== remelight:number ===')
    print(content[max(0,m.start()-30):m.start()+100])

# Check the save function in useAgentConfig for graph_memory_config
full2 = os.path.join(assets_dir, 'useAgentConfig-C5M2PK0z.js')
with open(full2, 'r', encoding='utf-8', errors='replace') as fh:
    ua = fh.read()

# Find the save function
idx2 = ua.find('updateAgentRunningConfig')
if idx2 >= 0:
    snippet2 = ua[max(0,idx2-50):idx2+400]
    print(f'\n=== Save function ===')
    print(snippet2)

# Check if graph_memory_config is handled in save
if 'graph_memory_config' in ua:
    print('graph_memory_config IS in the save function')
else:
    print('WARNING: graph_memory_config NOT in the save function!')
