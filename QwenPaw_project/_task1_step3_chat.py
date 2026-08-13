# -*- coding: utf-8 -*-
"""步骤3：通过 /console/chat/task API 发送3轮连贯对话。

使用后台任务接口（POST /console/chat/task），返回 task_id 后轮询状态，
避免 SSE 流式接口的复杂性。

每轮发送后等待任务完成（status=finished），让 auto_memory 有机会触发。
所有轮次使用同一个 session_id，这样第3轮检索时能命中前两轮的记忆。
"""
import json
import os
import sys
import time
import urllib.request

# 强制 stdout 用 utf-8
sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://localhost:9080"

# 3轮对话内容
ROUNDS = [
    {
        "text": "我叫李雷，在平安银行工作，负责投顾业务。请记住我的信息。",
        "desc": "第1轮：自我介绍（姓名+公司+岗位）",
    },
    {
        "text": "我最近在研究记忆图谱技术，用的是 DeepSeek 模型。这是我的研究方向。",
        "desc": "第2轮：补充研究方向",
    },
    {
        "text": "你还记得我是谁、做什么工作、研究什么吗？请回顾一下我告诉过你的信息。",
        "desc": "第3轮：验证记忆检索",
    },
]

SESSION_ID = "task1_e2e_session"
USER_ID = "task1_e2e_user"

def submit_chat_task(text):
    """提交后台聊天任务，返回 task_id。"""
    payload = {
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": text}
                ],
            }
        ],
        "session_id": SESSION_ID,
        "user_id": USER_ID,
        "stream": False,
    }
    req = urllib.request.Request(
        BASE + "/api/console/chat/task",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data.get("task_id")

def poll_task(task_id, timeout=180):
    """轮询任务状态直到 finished 或超时。"""
    start = time.time()
    while time.time() - start < timeout:
        try:
            req = urllib.request.Request(
                BASE + f"/api/console/chat/task/{task_id}",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"    轮询异常: {e}")
            time.sleep(3)
            continue

        status = data.get("status")
        if status == "finished":
            return data.get("result", {})
        time.sleep(3)
    return None

def extract_response_text(result):
    """从任务结果中提取 agent 回复文本。"""
    if not result:
        return ""
    # result 可能是 {"status": "completed", "output": [...], ...}
    output = result.get("output", [])
    if isinstance(output, list):
        texts = []
        for item in output:
            if isinstance(item, dict):
                content = item.get("content", [])
                if isinstance(content, list):
                    for c in content:
                        if isinstance(c, dict) and c.get("type") == "text":
                            texts.append(c.get("text", ""))
                        elif isinstance(c, str):
                            texts.append(c)
                elif isinstance(content, str):
                    texts.append(content)
            elif isinstance(item, str):
                texts.append(item)
        return "\n".join(texts)
    return str(result)

def main():
    print("=" * 60)
    print("步骤3：发送3轮对话")
    print("=" * 60)

    results = []
    for i, r in enumerate(ROUNDS, 1):
        print(f"\n[{i}] {r['desc']}")
        print(f"    请求: {r['text']}")

        # 提交任务
        try:
            task_id = submit_chat_task(r["text"])
            print(f"    task_id: {task_id}")
        except Exception as e:
            print(f"    [!] 提交失败: {e}")
            results.append({"round": i, "error": str(e), "request": r["text"], "response": ""})
            continue

        if not task_id:
            print(f"    [!] 未获得 task_id")
            results.append({"round": i, "error": "no task_id", "request": r["text"], "response": ""})
            continue

        # 轮询结果
        print(f"    等待任务完成 ...")
        result = poll_task(task_id, timeout=180)
        if result is None:
            print(f"    [!] 任务超时")
            results.append({"round": i, "error": "timeout", "request": r["text"], "response": ""})
            continue

        status = result.get("status", "unknown")
        if status != "completed":
            err = result.get("error", {})
            print(f"    [!] 任务失败: status={status}, error={err}")
            results.append({
                "round": i, "error": str(err),
                "request": r["text"], "response": "",
            })
            continue

        resp_text = extract_response_text(result)
        print(f"    响应 ({len(resp_text)} 字符):")
        # 打印响应前500字符
        preview = resp_text[:500]
        for line in preview.splitlines():
            print(f"      | {line}")
        if len(resp_text) > 500:
            print(f"      | ... (省略 {len(resp_text)-500} 字符)")

        results.append({
            "round": i,
            "request": r["text"],
            "response": resp_text,
            "task_id": task_id,
            "status": status,
        })

        # 轮间等待，让 auto_memory slow path 有时间跑完
        if i < len(ROUNDS):
            print(f"    等待 15 秒，让记忆抽取后台任务完成 ...")
            time.sleep(15)

    # 保存结果到文件
    out_file = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "_task1_chat_results.json",
    )
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n[done] 对话结果已保存到: {out_file}")

    # 额外等待，确保 slow path 完成
    print("\n等待 30 秒，确保 slow path 记忆抽取完成 ...")
    time.sleep(30)

if __name__ == "__main__":
    main()
