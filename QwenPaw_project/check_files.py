# -*- coding: utf-8 -*-
"""Check and sync all pcmg_lite files."""
import os
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
WS = os.path.join(SCRIPT_DIR, "qwenpaw", "agents", "memory", "pcmg_lite")
PKG = os.path.expandvars(r"%APPDATA%\Python\Python312\site-packages\qwenpaw\agents\memory\pcmg_lite")

print(f"WS:  {WS}  (exists={os.path.isdir(WS)})")
print(f"PKG: {PKG}  (exists={os.path.isdir(PKG)})")
print()

src_files = sorted([f for f in os.listdir(WS) if f.endswith(".py")])
pkg_files = sorted([f for f in os.listdir(PKG) if f.endswith(".py")])

print(f"Workspace has {len(src_files)} .py files")
print(f"Package has {len(pkg_files)} .py files")
print()

ws_set = set(src_files)
pkg_set = set(pkg_files)
missing_in_pkg = ws_set - pkg_set
extra_in_pkg = pkg_set - ws_set

if missing_in_pkg:
    print("Files in workspace but NOT in package:", sorted(missing_in_pkg))
if extra_in_pkg:
    print("Files in package but NOT in workspace:", sorted(extra_in_pkg))

# Show size comparison for common files
print("\nFile comparison:")
for f in sorted(ws_set & pkg_set):
    ws_size = os.path.getsize(os.path.join(WS, f))
    pkg_size = os.path.getsize(os.path.join(PKG, f))
    diff = "*** DIFF ***" if ws_size != pkg_size else "OK"
    print(f"  {f}: WS={ws_size}  PKG={pkg_size}  {diff}")

# Sync all files
print("\nSyncing all .py files...")
for f in src_files:
    src = os.path.join(WS, f)
    dst = os.path.join(PKG, f)
    try:
        shutil.copy2(src, dst)
        print(f"  OK: {f}")
    except Exception as e:
        print(f"  ERR: {f}: {e}")

# Also sync graph_memory_manager.py
ws_gmm = os.path.join(SCRIPT_DIR, "qwenpaw", "agents", "memory", "graph_memory_manager.py")
pkg_gmm = os.path.join(os.path.dirname(PKG), "graph_memory_manager.py")
if os.path.exists(ws_gmm):
    try:
        shutil.copy2(ws_gmm, pkg_gmm)
        print(f"  OK: graph_memory_manager.py")
    except Exception as e:
        print(f"  ERR: graph_memory_manager.py: {e}")

print("\nDONE")
