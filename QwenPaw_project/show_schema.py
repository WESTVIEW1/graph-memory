# -*- coding: utf-8 -*-
"""打印记忆图谱数据库的表结构。"""
import os
import sqlite3

DB = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default\memory_graph.db")

def main():
    conn = sqlite3.connect(DB)
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    for (t,) in tables:
        print(f"\n### 表: {t}")
        cols = conn.execute(f'PRAGMA table_info("{t}")').fetchall()
        for c in cols:
            print(f"  {c[1]} ({c[2]})")
    conn.close()

if __name__ == "__main__":
    main()
