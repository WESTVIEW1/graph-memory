# -*- coding: utf-8 -*-
"""检查服务器进程状态和日志。"""
import os

def main():
    log = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\qwenpaw.log")
    print("log path:", log)
    print("log exists:", os.path.exists(log))
    if os.path.exists(log):
        print("log size:", os.path.getsize(log))
        content = open(log, "r", encoding="utf-8", errors="ignore").read()
        print("log lines:", content.count("\n"))
        print("\n--- FIRST 500 ---")
        print(content[:500])
        print("\n--- LAST 1500 ---")
        print(content[-1500:])

    # 检查其他可能的日志位置
    for candidate in [
        r"%USERPROFILE%\.qwenpaw\logs",
        r"%LOCALAPPDATA%\qwenpaw",
    ]:
        p = os.path.expandvars(candidate)
        if os.path.isdir(p):
            print(f"\n[DIR] {p}:")
            for f in os.listdir(p)[-5:]:
                fp = os.path.join(p, f)
                print(f"   {f} ({os.path.getsize(fp)} bytes)")

if __name__ == "__main__":
    main()
