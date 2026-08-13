# -*- coding: utf-8 -*-
import os, sys, io, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')
full = os.path.join(assets_dir, 'useAgentConfig-C5M2PK0z.js')

with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

# Print the whole file content (it's only 4144 chars)
print('=== FULL FILE ===')
print(content)
