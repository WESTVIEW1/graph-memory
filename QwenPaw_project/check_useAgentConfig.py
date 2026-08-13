# -*- coding: utf-8 -*-
import os, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')

# Read useAgentConfig
full = os.path.join(assets_dir, 'useAgentConfig-C5M2PK0z.js')
with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

print(f'useAgentConfig-C5M2PK0z.js: {len(content)} chars')
print()

# Find memory_manager_backend context with broader range
idx = content.find('memory_manager_backend')
if idx >= 0:
    start = max(0, idx - 500)
    end = min(len(content), idx + 400)
    snippet = content[start:end]
    print(f'=== Context around memory_manager_backend ===')
    print(snippet)
    print()

# Search for I (the options object) definition
# Look for patterns like I={remelight:...} or const I={...}
for m in __import__('re').finditer(r'[;,]I=\{.{0,200}', content):
    print(f'=== I definition ===')
    print(m.group())

# Also search for K definition (the dropdown array)
for m in __import__('re').finditer(r'[;,]K=\{.{0,200}', content):
    print(f'=== K definition ===')
    print(m.group())
