# -*- coding: utf-8 -*-
"""找到所有 graph_memory 数据库文件，确认数据实际写在哪。"""
import os
import sqlite3

def check_db(path):
    if not os.path.exists(path):
        return None
    try:
        conn = sqlite3.connect(path)
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        info = {"path": path, "size": os.path.getsize(path)}
        for (t,) in tables:
            cnt = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            info[t] = cnt
        conn.close()
        return info
    except Exception as e:
        return {"path": path, "error": str(e)}

def main():
    candidates = [
        r"%USERPROFILE%\.qwenpaw\workspaces\default\memory_graph.db",
        r"%USERPROFILE%\.pcmg_lite\graph_memory.db",
        r"%USERPROFILE%\.pcmg_lite\memory_graph.db",
        r"%USERPROFILE%\.qwenpaw\memory_graph.db",
        r"%USERPROFILE%\memory_graph.db",
        r"e:\平安银行\C端投顾\记忆\GraphMemory0808\memory_graph.db",
        r"e:\平安银行\C端投顾\记忆\GraphMemory0808\QwenPaw_project\memory_graph.db",
    ]
    print("=== 搜索 graph memory 数据库 ===")
    for c in candidates:
        p = os.path.expandvars(c)
        info = check_db(p)
        if info:
            print(f"\n[FOUND] {info}")
        else:
            print(f"[--] {p}")

if __name__ == "__main__":
    main()
