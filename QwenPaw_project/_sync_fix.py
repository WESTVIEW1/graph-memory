# -*- coding: utf-8 -*-
"""同步工作区修复到 site-packages，并验证。"""
import hashlib
import os
import shutil

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    ws = os.path.join(script_dir, "qwenpaw")
    sp = os.path.expandvars(r"%APPDATA%\Python\Python312\site-packages\qwenpaw")

    files = [
        os.path.join("agents", "memory", "graph_memory_manager.py"),
    ]
    for rel in files:
        a = os.path.join(ws, rel)
        b = os.path.join(sp, rel)
        if os.path.exists(a):
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(a, b)
            ha = hashlib.md5(open(a, "rb").read()).hexdigest()[:10]
            hb = hashlib.md5(open(b, "rb").read()).hexdigest()[:10]
            print(f"[SYNC] {rel}: {ha} -> {hb} {'OK' if ha == hb else 'FAIL'}")
        else:
            print(f"[SKIP] {rel}: source missing")

    # 验证 site-packages 中的修复是否生效
    import sys
    sys.path = [p for p in sys.path if "QwenPaw" not in p and "GraphMemory" not in p]
    from qwenpaw.agents.memory.graph_memory_manager import GraphMemoryManager
    import inspect
    src = inspect.getsource(GraphMemoryManager._schedule_fast_path)
    has_flush = "flush_remaining" in src
    print(f"\n[VERIFY] _schedule_fast_path has flush_remaining: {has_flush}")

    # 验证配置读取修复
    from qwenpaw.config.config import load_agent_config
    cfg = load_agent_config("default")
    raw = getattr(cfg.running, "graph_memory_config", None)
    print(f"[VERIFY] graph_memory_config type: {type(raw).__name__}")
    if isinstance(raw, dict):
        print(f"[VERIFY] sqlite_db_path: {raw.get('sqlite_db_path')}")
        print(f"[VERIFY] llm_api_key set: {bool(raw.get('llm_api_key'))}")

    print("\nDONE")

if __name__ == "__main__":
    main()
