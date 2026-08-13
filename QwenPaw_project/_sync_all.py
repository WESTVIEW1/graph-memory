# -*- coding: utf-8 -*-
"""完全同步工作区 qwenpaw 到 site-packages，覆盖老版本。"""
import os
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(SCRIPT_DIR, "qwenpaw")
DST = os.path.expandvars(r"%APPDATA%\Python\Python312\site-packages\qwenpaw")

print(f"Source: {SRC}")
print(f"Target: {DST}")
print(f"Source exists: {os.path.isdir(SRC)}")
print(f"Target exists: {os.path.isdir(DST)}")

if not os.path.isdir(SRC):
    print("ERROR: Source not found!")
    sys.exit(1)

# Count files to copy
total = sum(1 for _ in os.walk(SRC) for f in _[2])
print(f"Files to copy: {total}")

# Remove old target (fresh copy)
if os.path.isdir(DST):
    print("Removing old target...")
    shutil.rmtree(DST, ignore_errors=True)

print("Copying...")
shutil.copytree(SRC, DST)

# Also copy root-level helper scripts (console fix etc.)
for fname in ["check_frontend.py", "fix_frontend.py", "fix_frontend_both.py",
              "final_verify.py", "final_e2e_test.py", "check_exports.py",
              "find_exact_sCt.py", "dump_useAgentConfig.py", "check_useAgentConfig.py"]:
    src_f = os.path.join(SCRIPT_DIR, fname)
    if os.path.isfile(src_f):
        dst_f = os.path.join(DST, fname)
        shutil.copy2(src_f, dst_f)

# Verify
print("Verifying...")
sys.path = [p for p in sys.path if "QwenPaw" not in p and "GraphMemory" not in p]
from qwenpaw import __version__
print(f"Installed version: {__version__}")

from qwenpaw.config.config import AgentsRunningConfig
has_field = "graph_memory_config" in AgentsRunningConfig.model_fields
print(f"graph_memory_config in RunningConfig: {has_field}")

from qwenpaw.agents.memory.base_memory_manager import memory_registry
backends = memory_registry.list_registered()
print(f"Registered backends: {backends}")

print("\nDONE - QwenPaw is now running workspace version!")
