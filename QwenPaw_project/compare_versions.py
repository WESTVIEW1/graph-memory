# -*- coding: utf-8 -*-
"""对比 site-packages 与工作区代码，确认运行版本。"""
import hashlib
import os

SP = os.path.expandvars(r"%APPDATA%\Python\Python312\site-packages\qwenpaw")
WS = os.path.expandvars(r"%~dp0%") if False else None
# 直接写死工作区路径
WS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "QwenPaw_project", "qwenpaw")
WS = os.path.normpath(WS)

print("=" * 60)
print("工作区 qwenpaw :", WS)
print("site-packages  :", SP)
print("=" * 60)

def md5(p):
    try:
        return hashlib.md5(open(p, "rb").read()).hexdigest()[:12]
    except Exception as e:
        return f"ERR:{e}"

def mtime(p):
    try:
        import datetime
        t = os.path.getmtime(p)
        return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return "?"

# 关键文件对比
files = [
    "agents/memory/graph_memory_manager.py",
    "agents/memory/base_memory_manager.py",
    "agents/middlewares.py",
    "agents/agent.py",
    "config/config.py",
    "console/index.html",
    "console/assets/index-CfpiNiXc.js",
    "services/workspace.py",
    "utils/console_static.py",
    "__init__.py",
]

print("\n--- 关键文件对比 (md5: 工作区 vs site-packages) ---")
for f in files:
    a = os.path.join(WS, f)
    b = os.path.join(SP, f)
    ea = os.path.exists(a)
    eb = os.path.exists(b)
    ha = md5(a) if ea else "MISSING"
    hb = md5(b) if eb else "MISSING"
    same = "SAME" if (ea and eb and ha == hb) else ("DIFF!" if (ea and eb) else ("ONLY-WS" if ea else "ONLY-SP"))
    print(f"  {f:<45} {same:<8} {ha} vs {hb}")

# site-packages 中 __init__.py 的时间
print("\n--- 修改时间 ---")
for f in files[:6]:
    a = os.path.join(WS, f)
    b = os.path.join(SP, f)
    if os.path.exists(a) and os.path.exists(b):
        print(f"  {f:<45} WS:{mtime(a)}  SP:{mtime(b)}")

# 统计文件数量差异
def walk_count(root):
    n = 0
    for _, _, fs in os.walk(root):
        n += len(fs)
    return n

print(f"\n--- 文件数量 ---")
print(f"  工作区: {walk_count(WS)}")
print(f"  site-packages: {walk_count(SP)}")
