# -*- coding: utf-8 -*-
"""查看记忆图谱抽取结果。

用法:
    python QwenPaw_project\\view_memory.py            # 查看全部
    python QwenPaw_project\\view_memory.py entity      # 只查实体
    python QwenPaw_project\\view_memory.py atom        # 只查记忆原子
    python QwenPaw_project\\view_memory.py episode     # 只查会话片段
    python QwenPaw_project\\view_memory.py topic       # 只查主题
    python QwenPaw_project\\view_memory.py edge        # 只查关系边
"""
import os
import sqlite3
import sys

DB = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default\memory_graph.db")

TABLES = {
    "episode": ["episode", "id", "title", "summary", "content", "session_id", "created_at"],
    "entity": ["entity", "id", "name", "entity_type", "summary", "aliases"],
    "atom": ["memory_atom", "id", "subject_type", "subject_id", "predicate",
             "object_type", "object_id", "object_value", "confidence", "status", "created_at"],
    "topic": ["topic", "id", "name", "label", "summary", "member_count"],
    "edge": ["memory_edge", "id", "rel_type", "src_type", "src_id",
             "tgt_type", "tgt_id", "weight", "confidence", "status"],
}

def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if not os.path.exists(DB):
        print(f"[!] 数据库不存在: {DB}")
        print("    请先在 QwenPaw 中和 agent 对话，触发记忆抽取。")
        return
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    print(f"记忆图谱数据库: {DB}")
    print("=" * 70)

    # 表概览
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    total = 0
    for (t,) in tables:
        cnt = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        total += cnt
        print(f"  {t}: {cnt} 行")
    print(f"  (合计 {total} 条记录)")
    print("=" * 70)

    def show(spec, limit=15):
        table = spec[0]
        cols = spec[1:]
        try:
            rows = conn.execute(
                f'SELECT * FROM "{table}" ORDER BY rowid DESC LIMIT {limit}'
            ).fetchall()
        except Exception as e:
            print(f"  [!] {table} 查询失败: {e}")
            return
        if not rows:
            print("  (空)")
            return
        for row in rows:
            parts = []
            for c in cols:
                v = row[c] if c in row.keys() else "?"
                s = str(v)
                if len(s) > 60:
                    s = s[:60] + "..."
                parts.append(f"{c}={s}")
            print(f"  - {', '.join(parts)}")

    if which in ("all", "episode"):
        print("\n### 会话片段 (episode)")
        show(TABLES["episode"])

    if which in ("all", "entity"):
        print("\n### 实体 (entity)")
        show(TABLES["entity"])

    if which in ("all", "atom"):
        print("\n### 记忆原子 (memory_atom)")
        show(TABLES["atom"])

    if which in ("all", "topic"):
        print("\n### 主题 (topic)")
        show(TABLES["topic"])

    if which in ("all", "edge"):
        print("\n### 关系边 (memory_edge)")
        show(TABLES["edge"])

    conn.close()

if __name__ == "__main__":
    main()
