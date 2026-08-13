# -*- coding: utf-8 -*-
"""Test 4 fixes: topic MEMBER_OF, time field, predicate_en, embedding config."""
import urllib.request, json, time, sqlite3, os

BASE = "http://localhost:9080"
DB = r"C:\Users\wzlin\.qwenpaw\workspaces\default\memory_graph.db"
SESSION = "test_4fixes_session"

def send_chat(content):
    payload = {
        "messages": [{"role": "user", "content": content}],
        "session_id": SESSION,
    }
    req = urllib.request.Request(
        f"{BASE}/api/console/chat/task",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    r = urllib.request.urlopen(req, timeout=120)
    task = json.load(r)
    task_id = task.get("task_id")
    if not task_id:
        print(f"  ERROR: no task_id, response: {task}")
        return None
    # Poll
    for _ in range(60):
        time.sleep(3)
        try:
            r2 = urllib.request.urlopen(f"{BASE}/api/console/chat/task/{task_id}", timeout=10)
            d = json.load(r2)
            if d.get("status") == "completed":
                return d
            if d.get("status") == "failed":
                print(f"  FAILED: {d}")
                return d
        except Exception as e:
            print(f"  poll error: {e}")
    print("  TIMEOUT")
    return None

print("=" * 60)
print("测试 4 个修复：")
print("=" * 60)

# 第1轮：包含时间信息 + 中文内容
print("\n[第1轮] 发送包含时间的信息...")
r1 = send_chat("我叫王芳，2023年加入腾讯，担任产品经理。2024年9月我去了日本京都旅游。请记住。")
if r1:
    print(f"  回复: {str(r1.get('result',''))[:200]}")
time.sleep(3)

# 第2轮：包含时间信息
print("\n[第2轮] 发送更多时间信息...")
r2 = send_chat("我计划2026年3月开始学习Python编程。请记录。")
if r2:
    print(f"  回复: {str(r2.get('result',''))[:200]}")
time.sleep(5)

# 第3轮：验证检索 + 时间
print("\n[第3轮] 验证检索（含时间查询）...")
r3 = send_chat("我什么时候加入腾讯的？什么时候去了日本？")
if r3:
    print(f"  回复: {str(r3.get('result',''))[:400]}")

# 等待 slow path 完成
print("\n[等待] slow path 抽取完成...")
time.sleep(15)

# 检查数据库
print("\n" + "=" * 60)
print("数据库验证：")
print("=" * 60)

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

# 检查新字段是否存在
c = conn.execute("PRAGMA table_info(memory_atom)")
cols = [row[1] for row in c.fetchall()]
print(f"\nmemory_atom 列: {cols}")
print(f"  predicate_en 存在: {'predicate_en' in cols}")
print(f"  time_value 存在: {'time_value' in cols}")
print(f"  time_granularity 存在: {'time_granularity' in cols}")

# 检查数据
print("\n--- memory_atom 数据 ---")
c = conn.execute("SELECT predicate, predicate_en, object_value, time_value, time_granularity, confidence FROM memory_atom WHERE status='active'")
atoms = [dict(r) for r in c.fetchall()]
print(f"总数: {len(atoms)}")
for a in atoms:
    print(f"  pred={a['predicate']} | pred_en={a.get('predicate_en')} | obj={a['object_value']} | time={a.get('time_value')}/{a.get('time_granularity')} | conf={a['confidence']}")

# 检查 topic MEMBER_OF
print("\n--- MEMBER_OF 边（修复1验证）---")
c = conn.execute("""
    SELECT me.src_type, me.src_id, me.tgt_id, t.name as topic_name
    FROM memory_edge me
    JOIN topic t ON t.id = me.tgt_id
    WHERE me.rel_type='MEMBER_OF' AND me.status='active'
""")
member_edges = [dict(r) for r in c.fetchall()]
print(f"MEMBER_OF 边数: {len(member_edges)}")
for e in member_edges[:10]:
    # 检查 src_id 是否真的是 atom_id（以 atm_ 开头）而非 entity_id
    is_atom = e['src_id'].startswith('atm_') if e['src_type'] == 'memory_atom' else e['src_id'].startswith('ent_')
    print(f"  {e['src_type']}:{e['src_id'][:16]} → topic:{e['topic_name']} (is_atom_id_correct={is_atom})")

# 检查 topic member_count
print("\n--- topic member_count ---")
c = conn.execute("SELECT name, member_count FROM topic WHERE status='active'")
for r in c.fetchall():
    print(f"  {r['name']}: member_count={r['member_count']}")

# 汇总
print("\n--- 表行数 ---")
for t in ['episode', 'entity', 'memory_atom', 'memory_edge', 'topic']:
    c = conn.execute(f"SELECT COUNT(*) FROM {t}")
    print(f"  {t}: {c.fetchone()[0]}")

conn.close()
print("\n验证完成。")
