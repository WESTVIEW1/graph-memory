# -*- coding: utf-8 -*-
"""Test 4 fixes with correct AgentRequest format."""
import urllib.request, json, time, sqlite3

BASE = "http://localhost:9080"
DB = r"C:\Users\wzlin\.qwenpaw\workspaces\default\memory_graph.db"
SESSION = "test_4fix_v3"

def send_chat(content_text):
    payload = {
        "input": [
            {
                "role": "user",
                "content": [{"type": "text", "text": content_text}],
            }
        ],
        "session_id": SESSION,
        "user_id": "default",
    }
    req = urllib.request.Request(
        f"{BASE}/api/console/chat/task",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    r = urllib.request.urlopen(req, timeout=30)
    d = json.load(r)
    task_id = d.get("task_id")
    if not task_id:
        print("  No task_id:", d)
        return None
    for _ in range(100):
        time.sleep(3)
        try:
            r2 = urllib.request.urlopen(f"{BASE}/api/console/chat/task/{task_id}", timeout=10)
            d2 = json.load(r2)
            if d2.get("status") == "finished":
                return d2.get("result")
        except Exception:
            pass
    return None

print("=== 第1轮 ===")
r1 = send_chat("我叫王芳，2023年加入腾讯，担任产品经理。2024年9月我去了日本京都旅游。请记住。")
if r1:
    out = r1.get("output", [])
    if out:
        for msg in out:
            for block in msg.get("content", []):
                if block.get("type") == "text":
                    print("回复:", block["text"][:200])
    else:
        print("result:", str(r1)[:200])
else:
    print("超时")

print("\n=== 第2轮 ===")
r2 = send_chat("我计划2026年3月开始学习Python编程。请记录。")
if r2:
    out = r2.get("output", [])
    if out:
        for msg in out:
            for block in msg.get("content", []):
                if block.get("type") == "text":
                    print("回复:", block["text"][:200])

print("\n=== 第3轮（验证检索+时间）===")
r3 = send_chat("我什么时候加入腾讯的？什么时候去了日本？")
if r3:
    out = r3.get("output", [])
    if out:
        for msg in out:
            for block in msg.get("content", []):
                if block.get("type") == "text":
                    print("回复:", block["text"][:400])

print("\n=== 等待 slow path ===")
time.sleep(25)

print("\n=== 数据库验证 ===")
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

# Schema
c = conn.execute("PRAGMA table_info(memory_atom)")
cols = [row[1] for row in c.fetchall()]
print(f"predicate_en: {'predicate_en' in cols} | time_value: {'time_value' in cols} | time_granularity: {'time_granularity' in cols}")

# Atoms
print("\n--- memory_atom ---")
c = conn.execute("SELECT predicate, predicate_en, object_value, time_value, time_granularity, confidence FROM memory_atom WHERE status='active'")
atoms = [dict(r) for r in c.fetchall()]
print(f"总数: {len(atoms)}")
for a in atoms:
    print(f"  pred={a['predicate']} | pred_en={a.get('predicate_en')} | obj={a['object_value']} | time={a.get('time_value')}/{a.get('time_granularity')} | conf={a['confidence']}")

# MEMBER_OF
print("\n--- MEMBER_OF 边（修复1验证）---")
c = conn.execute("""
    SELECT me.src_type, me.src_id, t.name
    FROM memory_edge me JOIN topic t ON t.id = me.tgt_id
    WHERE me.rel_type='MEMBER_OF' AND me.status='active'
""")
edges = [dict(r) for r in c.fetchall()]
print(f"MEMBER_OF 边数: {len(edges)}")
for e in edges[:10]:
    is_atom = e['src_id'].startswith('atm_')
    print(f"  {e['src_type']}:{e['src_id'][:20]} → topic:{e['name']} (src_is_atom={is_atom})")

# topic
print("\n--- topic ---")
c = conn.execute("SELECT name, member_count FROM topic WHERE status='active'")
for r in c.fetchall():
    print(f"  {r['name']}: member_count={r['member_count']}")

# 表行数
print("\n--- 表行数 ---")
for t in ['episode', 'entity', 'memory_atom', 'memory_edge', 'topic']:
    c = conn.execute(f"SELECT COUNT(*) FROM {t}")
    print(f"  {t}: {c.fetchone()[0]}")

conn.close()
print("\n验证完成。")
