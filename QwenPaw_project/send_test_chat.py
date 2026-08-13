# -*- coding: utf-8 -*-
"""通过 console chat API 发送测试消息，触发记忆图谱抽取。"""
import json
import time
import urllib.request

def main():
    # 1. 获取当前会话 ID（先看有没有历史 chat）
    base = "http://localhost:9080/api/console"

    payload = {
        "input": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "我叫李雷，在平安银行工作，负责投顾业务。"
                        "我的爱好是研究记忆图谱技术。"
                    }
                ],
            }
        ],
        "session_id": "mem_test_001",
        "user_id": "mem_test_user",
        "stream": False,
    }

    req = urllib.request.Request(
        base + "/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    print("[1] 发送测试消息 ...")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read().decode("utf-8", "ignore")
            print(f"[1] HTTP {resp.status}, 响应长度 {len(data)}")
            print(f"[1] 响应片段: {data[:300]}")
    except Exception as e:
        print(f"[1] 发送失败: {e}")
        # 即使 HTTP 失败，聊天可能已在后台运行
        pass

    # 2. 等待后台任务完成抽取
    print("\n[2] 等待记忆抽取（后台 slow path，可能需要 30-60 秒）...")
    for i in range(12):
        time.sleep(10)
        # 检查数据库行数
        import sqlite3, os
        db_path = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default\memory_graph.db")
        if os.path.exists(db_path):
            conn = sqlite3.connect(db_path)
            try:
                ep = conn.execute('SELECT COUNT(*) FROM "episode"').fetchone()[0]
                ent = conn.execute('SELECT COUNT(*) FROM "entity"').fetchone()[0]
                atom = conn.execute('SELECT COUNT(*) FROM "memory_atom"').fetchone()[0]
                print(f"    [{i+1}] episode={ep} entity={ent} atom={atom}")
                if ep > 0 and atom > 0:
                    print("[2] 记忆抽取成功!")
                    conn.close()
                    return
            except Exception as e:
                print(f"    [{i+1}] 查询失败: {e}")
            conn.close()
    print("[2] 等待超时")

if __name__ == "__main__":
    main()
