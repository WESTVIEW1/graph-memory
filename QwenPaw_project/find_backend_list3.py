# -*- coding: utf-8 -*-
import os, re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')
full = os.path.join(assets_dir, 'index-CfpiNiXc.js')

with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

print(f'File size: {len(content)} chars')

# Find the exact block with remelight/tabKey/remeLightMemory
idx = content.find('remeLightMemory')
if idx >= 0:
    # Print 500 chars before and after
    start = max(0, idx - 300)
    end = min(len(content), idx + 500)
    print(f'\n=== Block around "remeLightMemory" (pos {idx}) ===')
    print(content[start:end])

# Also find "adbpgMemory"
idx2 = content.find('adbpgMemory')
if idx2 >= 0:
    start = max(0, idx2 - 200)
    end = min(len(content), idx2 + 300)
    print(f'\n=== Block around "adbpgMemory" (pos {idx2}) ===')
    print(content[start:end])

# Find the complete Jjt (options array)
idx3 = content.find('Jjt=')
if idx3 >= 0:
    start = max(0, idx3 - 100)
    end = min(len(content), idx3 + 400)
    print(f'\n=== Block around "Jjt=" (pos {idx3}) ===')
    print(content[start:end])

# Find memoryManagerBackend selections / interceptors
idx4 = content.find('pcmg_graph')
print(f'\npcmg_graph found at: {idx4}')

# Find the XHR interceptor for memory_manager_backend
idx5 = content.find('memory_manager_backend')
for i in range(min(5, idx5)):
    pos = content.find('memory_manager_backend', idx5 + i if i > 0 else 0)
    if pos >= 0:
        start = max(0, pos - 200)
        end = min(len(content), pos + 200)
        print(f'\n=== memory_manager_backend at pos {pos} ===')
        print(content[start:end])
