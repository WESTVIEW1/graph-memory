# -*- coding: utf-8 -*-
"""步骤4：验证数据库存储。

查询 memory_graph.db 各表行数 + 关键记录摘录。
"""
import os
import sqlite3
import sys
import json

sys.stdout.reconfigure(encoding="utf-8")

DB = r"C:\Users\wzlin\.qwenpaw\workspaces\default\memory_graph.db"

def main():
    print("=" * 60)
    print("步骤4：验证数据库存储")
    print("=" * 60)

    if not os.path.exists(DB):
        print(f"[!] DB 不存在: {DB}")
        return

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    # 表概览
    print("\n[1] 表行数概览:")
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()]
    counts = {}
    for t in tables:
        cnt = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        counts[t] = cnt
        print(f"  {t}: {cnt} 行")

    # episode 摘录
    print("\n[2] episode 表摘录:")
    rows = conn.execute(
        'SELECT id, title, summary, session_id, created_at FROM "episode" ORDER BY rowid LIMIT 10'
    ).fetchall()
    for r in rows:
        summary = str(r["summary"] or "")[:100]
        print(f"  - id={str(r['id'])[:12]}, title={r['title']}, summary={summary}, session={r['session_id']}")

    # entity 摘录
    print("\n[3] entity 表摘录:")
    rows = conn.execute(
        'SELECT id, name, entity_type, summary FROM "entity" ORDER BY rowid LIMIT 20'
    ).fetchall()
    for r in rows:
        print(f"  - name={r['name']}, type={r['entity_type']}, summary={str(r['summary'] or '')[:60]}")

    # memory_atom 摘录
    print("\n[4] memory_atom 表摘录:")
    rows = conn.execute(
        'SELECT id, subject_type, subject_id, predicate, object_type, object_id, object_value, confidence, status FROM "memory_atom" ORDER BY rowid LIMIT 30'
    ).fetchall()
    for r in rows:
        obj = r["object_value"] or ""
        if len(obj) > 50:
            obj = obj[:50] + "..."
        print(f"  - subj={r['subject_type']}({str(r['subject_id'])[:8]}), pred={r['predicate']}, obj={r['object_type']}({str(r['object_id'])[:8]})={obj}, conf={r['confidence']}, status={r['status']}")

    # memory_edge 摘录
    print("\n[5] memory_edge 表摘录:")
    rows = conn.execute(
        'SELECT id, rel_type, src_type, src_id, tgt_type, tgt_id, weight, confidence, status FROM "memory_edge" ORDER BY rowid LIMIT 20'
    ).fetchall()
    for r in rows:
        print(f"  - rel={r['rel_type']}, src={r['src_type']}({str(r['src_id'])[:8]}), tgt={r['tgt_type']}({str(r['tgt_id'])[:8]}), w={r['weight']}, conf={r['confidence']}, status={r['status']}")

    # topic 摘录
    print("\n[6] topic 表摘录:")
    rows = conn.execute(
        'SELECT id, name, label, summary, member_count FROM "topic" ORDER BY rowid LIMIT 10'
    ).fetchall()
    for r in rows:
        print(f"  - name={r['name']}, label={r['label']}, members={r['member_count']}, summary={str(r['summary'] or '')[:60]}")

    # 保存结果
    out = {
        "counts": counts,
        "episodes": [dict(r) for r in conn.execute('SELECT * FROM "episode"').fetchall()],
        "entities": [dict(r) for r in conn.execute('SELECT * FROM "entity"').fetchall()],
        "atoms": [dict(r) for r in conn.execute('SELECT * FROM "memory_atom"').fetchall()],
        "edges": [dict(r) for r in conn.execute('SELECT * FROM "memory_edge"').fetchall()],
        "topics": [dict(r) for r in conn.execute('SELECT * FROM "topic"').fetchall()],
    }
    out_file = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "_task1_db_results.json",
    )
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    print(f"\n[done] DB 结果已保存到: {out_file}")

    conn.close()

if __name__ == "__main__":
    main()
