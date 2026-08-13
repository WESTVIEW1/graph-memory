# -*- coding: utf-8 -*-
import os, sys, io, shutil
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

pkg = os.path.expandvars(r'%APPDATA%\Python\Python312\site-packages\qwenpaw\console\assets')

# ===== Step 1: Patch package's index-CfpiNiXc.js =====
index_path = os.path.join(pkg, 'index-CfpiNiXc.js')
with open(index_path, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

print(f'Package index-CfpiNiXc.js: {len(content)} chars')

# (A) Add pcmg_graph to sCt
old_sCt = ',sCt={remelight:{configField:"reme_light_memory_config",component:Rve,label:"remelight",tabKey:"remeLightMemory"},adbpg:{configField:"adbpg_memory_config",component:wve,label:"adbpg",tabKey:"adbpgMemory"}},Jj'
new_sCt = ',sCt={remelight:{configField:"reme_light_memory_config",component:Rve,label:"remelight",tabKey:"remeLightMemory"},adbpg:{configField:"adbpg_memory_config",component:wve,label:"adbpg",tabKey:"adbpgMemory"},pcmg_graph:{configField:"graph_memory_config",component:Rve,label:"pcmg_graph (graph)",tabKey:"pcmgGraph"}},Jj'

if old_sCt not in content:
    print('FAIL: sCt pattern not in package file')
    # Search for variations
    for i, pattern in enumerate(['tabKey:"adbpgMemory"}}', 'adbpgMemory', 'remeLightMemory']):
        idx = content.find(pattern)
        if idx >= 0:
            print(f'  Found "{pattern}" at {idx}')
    sys.exit(1)

content = content.replace(old_sCt, new_sCt)
print('OK: sCt patched in package')

# (B) Update tooltips in package
tools = [
    ('可选 remelight（本地文件）、adbpg（云端数据库）或 none（关闭记忆）',
     '可选 remelight（本地文件）、adbpg（云端数据库）、pcmg_graph（记忆图谱）或 none（关闭记忆）'),
    ('Choose remelight (local files), adbpg (cloud database), or none (disable memory).',
     'Choose remelight (local files), adbpg (cloud database), pcmg_graph (memory graph), or none (disable memory).'),
]

for old_t, new_t in tools:
    if old_t in content:
        content = content.replace(old_t, new_t)
        print(f'OK: tooltip patched in package')
    elif new_t in content:
        print(f'SKIP: tooltip already patched in package')
    else:
        print(f'WARN: tooltip not found in package')

with open(index_path, 'w', encoding='utf-8') as fh:
    fh.write(content)
print('SAVED package index-CfpiNiXc.js')

# ===== Step 2: Check package's useAgentConfig.js =====
# Find the file with matching pattern
for fname in os.listdir(pkg):
    if 'useAgentConfig' in fname and fname.endswith('.js'):
        full = os.path.join(pkg, fname)
        with open(full, 'r', encoding='utf-8', errors='replace') as fh:
            ua = fh.read()
        print(f'\nPackage {fname}: {len(ua)} chars')
        if 'memory_manager_backend' in ua:
            print('  Contains memory_manager_backend check')
        if 'pcmg_graph' in ua:
            print('  pcmg_graph already present')
        else:
            print('  pcmg_graph NOT present (imported from index.js, no change needed)')

# ===== Verification =====
with open(index_path, 'r', encoding='utf-8', errors='replace') as fh:
    v = fh.read()

print(f'\n=== FINAL VERIFICATION (package) ===')
print(f'pcmg_graph: {"YES" if "pcmg_graph" in v else "NO"}')
print(f'pcmgGraph: {"YES" if "pcmgGraph" in v else "NO"}')
print(f'记忆图谱: {"YES" if "记忆图谱" in v else "NO"}')

# Also verify project copy
proj_assets = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')
proj_index = os.path.join(proj_assets, 'index-CfpiNiXc.js')
with open(proj_index, 'r', encoding='utf-8', errors='replace') as fh:
    pv = fh.read()

print(f'\n=== FINAL VERIFICATION (project) ===')
print(f'pcmg_graph: {"YES" if "pcmg_graph" in pv else "NO"}')
print(f'pcmgGraph: {"YES" if "pcmgGraph" in pv else "NO"}')

print('\n=== ALL DONE ===')
print('1. Frontend JS patched in both project and site-packages')
print('2. Backend config.py has graph_memory_config field')
print('3. agent.json has graph_memory_config with enabled:true')
print('4. graph_memory_manager.py fixed getattr -> dict.get')
print('5. RESTART QWENPAW to apply changes')
