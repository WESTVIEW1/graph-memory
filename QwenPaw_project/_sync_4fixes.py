# -*- coding: utf-8 -*-
"""Sync 4-bug-fix changes to site-packages."""
import os, shutil

WS = r'e:\平安银行\C端投顾\记忆\GraphMemory0808\QwenPaw_project\qwenpaw'
SP = os.path.expandvars(r'%APPDATA%\Python\Python312\site-packages\qwenpaw')

files = [
    r'agents\memory\pcmg_lite\pipeline.py',
    r'agents\memory\pcmg_lite\sqlite_db.py',
    r'agents\memory\pcmg_lite\prompts.py',
    r'agents\memory\pcmg_lite\config.py',
    r'agents\memory\pcmg_lite\search_engine.py',
    r'agents\memory\graph_memory_manager.py',
]

for f in files:
    src = os.path.join(WS, f)
    dst = os.path.join(SP, f)
    shutil.copy2(src, dst)
    print(f'Synced: {f}')

print('\nAll files synced. Now restart server.')
