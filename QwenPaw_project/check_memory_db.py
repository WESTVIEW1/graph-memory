# -*- coding: utf-8 -*-
"""查看记忆图谱数据库的抽取结果。"""
import os
import sqlite3
import sys

def main():
    db_path = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default\memory_graph.db")
    print("=" * 60)
    print("记忆图谱数据库:", db_path)
    print("=" * 60)

    if not os.path.exists(db_path):
        print("[!] 数据库文件不存在！记忆图谱可能还没开始工作。")
        print("    需要先和 agent 对话，触发 auto_memory 持久化。")
        return

    print(f"数据库大小: {os.path.getsize(db_path):,} bytes")
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    tables = cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    if not tables:
        print("[!] 数据库为空（没有表）。记忆图谱还没写入任何数据。")
        return

    print("\n--- 数据表概览 ---")
    for (t,) in tables:
        cnt = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        print(f"  {t:<25} {cnt:>6} 行")

    print("\n--- 各表抽样内容 ---")
    for (t,) in tables:
        cnt = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        if cnt == 0:
            continue
        try:
            cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
        except Exception:
            continue
        print(f"\n### 表: {t} ({cnt} 行)")
        print(f"    字段: {cols}")
        # 选前5行
        try:
            rows = cur.execute(f'SELECT * FROM "{t}" LIMIT 5').fetchall()
            for row in rows:
                shown = []
                for c, v in zip(cols, row):
                    s = str(v)
                    if len(s) > 120:
                        s = s[:120] + "..."
                    shown.append(f"{c}={s}")
                print(f"    - {', '.join(shown)}")
        except Exception as e:
            print(f"    读取失败: {e}")

    conn.close()

if __name__ == "__main__":
    main()
