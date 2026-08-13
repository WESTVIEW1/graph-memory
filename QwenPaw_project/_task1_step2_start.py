# -*- coding: utf-8 -*-
"""步骤2：启动服务器（后台进程），验证工作区源码 + API。"""
import os
import subprocess
import sys
import time
import urllib.request
import json

def main():
    print("=" * 60)
    print("步骤2：启动服务器")
    print("=" * 60)

    ws_root = r"e:\平安银行\C端投顾\记忆\GraphMemory0808"
    run_script = os.path.join(ws_root, "QwenPaw_project", "run_workspace.py")

    # 启动服务器（后台进程，不阻塞）
    print(f"\n[1] 启动服务器: python {run_script} app --port 9080")
    log_file = os.path.join(ws_root, "QwenPaw_project", "_server_stdout.log")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    with open(log_file, "w", encoding="utf-8") as lf:
        proc = subprocess.Popen(
            [sys.executable, run_script, "app", "--port", "9080"],
            stdout=lf,
            stderr=subprocess.STDOUT,
            cwd=ws_root,
            env=env,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    print(f"  服务器 PID: {proc.pid}")
    print(f"  日志文件: {log_file}")

    # 写 PID 到文件，方便后续停止
    pid_file = os.path.join(ws_root, "QwenPaw_project", "_server.pid")
    with open(pid_file, "w") as f:
        f.write(str(proc.pid))

    # 等待服务器启动
    print("\n[2] 等待服务器启动（最多 60 秒）...")
    base = "http://localhost:9080"
    ready = False
    for i in range(30):
        time.sleep(2)
        try:
            with urllib.request.urlopen(base + "/api/agents/default", timeout=5) as resp:
                data = resp.read().decode("utf-8", "ignore")
                print(f"  [{i+1}] API 可达，HTTP {resp.status}")
                ready = True
                # 解析返回
                try:
                    j = json.loads(data)
                    running = j.get("running", {}) if isinstance(j, dict) else {}
                    backend = running.get("memory_manager_backend", "N/A")
                    print(f"  [{i+1}] memory_manager_backend = {backend}")
                except Exception:
                    print(f"  [{i+1}] 响应片段: {data[:200]}")
                break
        except Exception as e:
            # 检查日志
            if os.path.exists(log_file):
                try:
                    with open(log_file, "r", encoding="utf-8", errors="ignore") as lf:
                        tail = lf.read()[-500:]
                    print(f"  [{i+1}] 等待中... ({e}) 日志尾: {tail[-200:]}")
                except Exception:
                    print(f"  [{i+1}] 等待中... ({e})")
            else:
                print(f"  [{i+1}] 等待中... ({e})")

    if not ready:
        print("\n[!] 服务器启动失败")
        if os.path.exists(log_file):
            with open(log_file, "r", encoding="utf-8", errors="ignore") as lf:
                print("完整日志:")
                print(lf.read()[-3000:])
        sys.exit(1)

    # 检查日志是否包含工作区源码标识
    print("\n[3] 检查启动日志 ...")
    if os.path.exists(log_file):
        with open(log_file, "r", encoding="utf-8", errors="ignore") as lf:
            content = lf.read()
        if "Using workspace source" in content:
            # 找到那一行
            for line in content.splitlines():
                if "Using workspace source" in line:
                    print(f"  ✓ {line.strip()}")
                    break
        else:
            print("  [!] 未找到 'Using workspace source' 标识")
            print(f"  日志尾: {content[-1000:]}")

    print("\n[done] 步骤2完成，服务器已就绪")

if __name__ == "__main__":
    main()
