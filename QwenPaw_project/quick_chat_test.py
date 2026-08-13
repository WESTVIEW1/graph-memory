# -*- coding: utf-8 -*-
"""Quick chat test via SSE endpoint."""
import urllib.request, json, time

payload = {
    "messages": [{"role": "user", "content": "你好，我叫测试用户"}],
    "session_id": "s3",
}
req = urllib.request.Request(
    "http://localhost:9080/api/console/chat",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
try:
    r = urllib.request.urlopen(req, timeout=120)
    raw = r.read().decode("utf-8", "ignore")
    print("Response length:", len(raw))
    # SSE format: data: {...}\n\n
    lines = raw.split("\n")
    for line in lines[-20:]:
        if line.strip():
            print(line[:200])
except Exception as e:
    print("ERROR:", e)

# Wait for slow path
print("\nWaiting 20s for slow path...")
time.sleep(20)

# Check DB
import sqlite3
DB = r"C:\Users\wzlin\.qwenpaw\workspaces\default\memory_graph.db"
conn = sqlite3.connect(DB)
for t in ["episode", "entity", "memory_atom", "memory_edge", "topic"]:
    c = conn.execute(f"SELECT COUNT(*) FROM {t}")
    print(f"  {t}: {c.fetchone()[0]}")
conn.close()
