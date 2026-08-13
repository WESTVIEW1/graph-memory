# -*- coding: utf-8 -*-
import os, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

assets_dir = os.path.join(os.path.dirname(__file__), 'qwenpaw', 'console', 'assets')

# 1. Fix index-CfpiNiXc.js - add pcmg_graph to sCt (backend options object)
full = os.path.join(assets_dir, 'index-CfpiNiXc.js')
with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

# Find the sCt object definition
old_sCt = 'sCt={remelight:{label:"remelight",tabKey:"remeLightMemory"},adbpg:{configField:"adbpg_memory_config",component:wve,label:"adbpg",tabKey:"adbpgMemory"}}'
new_sCt = 'sCt={remelight:{label:"remelight",tabKey:"remeLightMemory"},adbpg:{configField:"adbpg_memory_config",component:wve,label:"adbpg",tabKey:"adbpgMemory"},pcmg_graph:{label:"pcmg_graph (graph)",tabKey:"pcmgGraph"}}'

if old_sCt in content:
    print('FOUND sCt in index-CfpiNiXc.js')
    content = content.replace(old_sCt, new_sCt)
    with open(full, 'w', encoding='utf-8') as fh:
        fh.write(content)
    print('REPLACED sCt in index-CfpiNiXc.js')
else:
    print('NOT FOUND exact sCt in index-CfpiNiXc.js')
    # Try the variant without special chars
    if 'remeLightMemory' in content:
        idx = content.find('remeLightMemory')
        print('Context around:', content[max(0,idx-100):idx+200])

# 2. Fix Chinese tooltip
tools = [
    ('可选 remelight（本地文件）、adbpg（云端数据库）或 none（关闭记忆）',
     '可选 remelight（本地文件）、adbpg（云端数据库）、pcmg_graph（记忆图谱）或 none（关闭记忆）'),
    ('Choose remelight (local files), adbpg (cloud database), or none (disable memory).',
     'Choose remelight (local files), adbpg (cloud database), pcmg_graph (memory graph), or none (disable memory).'),
]

# Re-read
with open(full, 'r', encoding='utf-8', errors='replace') as fh:
    content = fh.read()

for old_t, new_t in tools:
    if old_t in content:
        content = content.replace(old_t, new_t)
        print(f'REPLACED tooltip: {old_t[:50]}...')
    else:
        print(f'NOT FOUND tooltip: {old_t[:50]}...')

# Save
with open(full, 'w', encoding='utf-8') as fh:
    fh.write(content)

# 3. Check index-Bbk-YOou.js 
full2 = os.path.join(assets_dir, 'index-Bbk-YOou.js')
with open(full2, 'r', encoding='utf-8', errors='replace') as fh:
    content2 = fh.read()

print(f'\n=== index-Bbk-YOou.js ({len(content2)} chars) ===')
# Find remelight context
idx = content2.find('remelight')
if idx >= 0:
    start = max(0, idx - 100)
    end = min(len(content2), idx + 200)
    print(content2[start:end])
else:
    print('remelight NOT found')

# 4. Check useAgentConfig-C5M2PK0z.js
full3 = os.path.join(assets_dir, 'useAgentConfig-C5M2PK0z.js')
with open(full3, 'r', encoding='utf-8', errors='replace') as fh:
    content3 = fh.read()

print(f'\n=== useAgentConfig-C5M2PK0z.js ({len(content3)} chars) ===')
idx = content3.find('remelight')
if idx >= 0:
    start = max(0, idx - 50)
    end = min(len(content3), idx + 300)
    print(content3[start:end])
else:
    print('remelight NOT found')
