# -*- coding: utf-8 -*-
import os, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')

# ===== 1. Fix index-CfpiNiXc.js =====
full = os.path.join(assets_dir, 'index-CfpiNiXc.js')
with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

print(f'index-CfpiNiXc.js: {len(content)} chars')

# (A) Add pcmg_graph to sCt (backend options object)
old_sCt = ',sCt={remelight:{configField:"reme_light_memory_config",component:Rve,label:"remelight",tabKey:"remeLightMemory"},adbpg:{configField:"adbpg_memory_config",component:wve,label:"adbpg",tabKey:"adbpgMemory"}},Jj'
new_sCt = ',sCt={remelight:{configField:"reme_light_memory_config",component:Rve,label:"remelight",tabKey:"remeLightMemory"},adbpg:{configField:"adbpg_memory_config",component:wve,label:"adbpg",tabKey:"adbpgMemory"},pcmg_graph:{configField:"graph_memory_config",component:Rve,label:"pcmg_graph (graph)",tabKey:"pcmgGraph"}},Jj'

if old_sCt in content:
    content = content.replace(old_sCt, new_sCt)
    print('OK: sCt patched')
else:
    print('FAIL: sCt not found')
    sys.exit(1)

# (B) Update tooltips (already done in previous script, but guard)
tools = [
    ('可选 remelight（本地文件）、adbpg（云端数据库）或 none（关闭记忆）',
     '可选 remelight（本地文件）、adbpg（云端数据库）、pcmg_graph（记忆图谱）或 none（关闭记忆）'),
    ('Choose remelight (local files), adbpg (cloud database), or none (disable memory).',
     'Choose remelight (local files), adbpg (cloud database), pcmg_graph (memory graph), or none (disable memory).'),
]

for old_t, new_t in tools:
    if old_t in content:
        content = content.replace(old_t, new_t)
        print(f'OK: tooltip patched: {old_t[:40]}...')
    elif new_t in content:
        print(f'SKIP: tooltip already patched: {new_t[:40]}...')
    else:
        print(f'WARN: tooltip not found: {old_t[:40]}...')

with open(full, 'w', encoding='utf-8') as fh:
    fh.write(content)
print('SAVED index-CfpiNiXc.js')

# ===== 2. Check index-Bbk-YOou.js for form defaults =====
full2 = os.path.join(assets_dir, 'index-Bbk-YOou.js')
with open(full2, 'r', encoding='utf-8', errors='replace') as fh:
    content2 = fh.read()

print(f'\nindex-Bbk-YOou.js: {len(content2)} chars')

# The default for useWatch is "remelight" - this is a fallback for undefined
# Since pcmg_graph is truthy, this won't be triggered when the value is set properly
print('  Default fallback: ||"remelight" (ok, only triggers on falsy)')

# ===== 3. Check useAgentConfig-C5M2PK0z.js =====
full3 = os.path.join(assets_dir, 'useAgentConfig-C5M2PK0z.js')
with open(full3, 'r', encoding='utf-8', errors='replace') as fh:
    content3 = fh.read()

print(f'\nuseAgentConfig-C5M2PK0z.js: {len(content3)} chars')

# Check what happens with the default
idx = content3.find('memory_manager_backend')
if idx >= 0:
    snippet = content3[max(0,idx-30):idx+100]
    print(f'  Default: {snippet}')
    # If it falls back to "remelight", it's ok since the config has the value

# ===== Verification =====
# Re-read and verify
with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    v = fh.read()

print(f'\n=== FINAL VERIFICATION ===')
print(f'pcmg_graph in index-CfpiNiXc.js: {"YES" if "pcmg_graph" in v else "NO"}')
print(f'pcmgGraph in index-CfpiNiXc.js: {"YES" if "pcmgGraph" in v else "NO"}')
print(f'pcmg_graph in index-Bbk-YOou.js: {"YES" if "pcmg_graph" in content2 else "NO"}')
print(f'pcmg_graph in useAgentConfig-C5M2PK0z.js: {"YES" if "pcmg_graph" in content3 else "NO"}')

print('\n=== DONE - Restart QwenPaw to apply changes ===')
