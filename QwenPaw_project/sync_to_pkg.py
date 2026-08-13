# -*- coding: utf-8 -*-
"""Sync to site-packages qwenpaw (the version Python actually imports)."""
import os
import shutil
import sys

# Source: project workspace (where our modified files live)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(SCRIPT_DIR, "qwenpaw")

# Target: the site-packages version Python actually imports
PKG = os.path.expandvars(r"%APPDATA%\Python\Python312\site-packages\qwenpaw")

print(f"Source: {SRC}")
print(f"Target: {PKG}")
print()

# Files to copy
FILES = [
    "config\\config.py",
    "agents\\memory\\pcmg_lite\\search_engine.py",
    "agents\\memory\\pcmg_lite\\pipeline.py",
    "agents\\memory\\pcmg_lite\\sqlite_db.py",
]

ok = 0
fail = 0
for rel in FILES:
    src = os.path.join(SRC, rel)
    dst = os.path.join(PKG, rel)
    if not os.path.exists(src):
        print(f"  MISSING: {rel}")
        fail += 1
        continue
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        # Delete existing to avoid permission issues
        if os.path.exists(dst):
            os.remove(dst)
        shutil.copy2(src, dst)
        print(f"  OK: {os.path.basename(rel)}  ({os.path.getsize(dst)} bytes)")
        ok += 1
    except PermissionError:
        print(f"  LOCKED: {rel}  (kill python processes first!)")
        fail += 1
    except Exception as e:
        print(f"  ERR: {rel}: {e}")
        fail += 1

# Also fix graph_memory_manager.py
gmm = os.path.join(PKG, "agents", "memory", "graph_memory_manager.py")
if os.path.exists(gmm):
    with open(gmm, "r", encoding="utf-8") as f:
        content = f.read()
    
    old = "            val = getattr(raw_cfg, attr, None)"
    new = "            val = raw_cfg.get(attr) if isinstance(raw_cfg, dict) else getattr(raw_cfg, attr, None)"
    
    if old in content:
        content = content.replace(old, new)
        with open(gmm, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"  FIXED: graph_memory_manager.py (getattr -> dict.get)")
        ok += 1
    else:
        print(f"  NOTE: graph_memory_manager.py already ok or pattern changed")

print(f"\nResult: {ok} success, {fail} failed")
if fail > 0:
    print("STOP QwenPaw (taskkill /f /im python.exe) and run again!")

# Final verification
sys.path = [p for p in sys.path if "QwenPaw" not in p and "GraphMemory" not in p]
from qwenpaw.config.config import AgentsRunningConfig
has_field = "graph_memory_config" in AgentsRunningConfig.model_fields
print(f"\nVerification: graph_memory_config in RunningConfig = {has_field}")
print("DONE")
