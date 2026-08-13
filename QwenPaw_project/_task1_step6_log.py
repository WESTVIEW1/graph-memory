# -*- coding: utf-8 -*-
"""步骤6：检查服务器日志，确认记忆抽取链路正常。"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

# 可能的日志位置
LOG_PATHS = [
    r"C:\Users\wzlin\.qwenpaw\qwenpaw.log",
    r"C:\Users\wzlin\.qwenpaw\logs\qwenpaw.log",
    r"e:\平安银行\C端投顾\记忆\GraphMemory0808\QwenPaw_project\_server_stdout.log",
]

# 关注的关键词
POSITIVE = [
    "Episode created",
    "Slow path",
    "entities=",
    "Fast path",
    "auto_memory",
    "memory_search",
    "auto_memory_search",
]
NEGATIVE = [
    "Fast path failed",
    "Slow path failed",
    "Failed to parse LLM extraction response",
    "ERROR",
    "Traceback",
]

def scan_log(path):
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()
    return lines

def main():
    print("=" * 60)
    print("步骤6：检查服务器日志")
    print("=" * 60)

    all_lines = []
    used_path = None
    for p in LOG_PATHS:
        print(f"\n尝试读取: {p}")
        lines = scan_log(p)
        if lines is not None:
            print(f"  找到日志，共 {len(lines)} 行")
            all_lines.extend(lines)
            used_path = p
        else:
            print(f"  不存在")

    if not all_lines:
        print("\n[!] 未找到任何日志文件")
        return

    # 只看最近 1000 行
    recent = all_lines[-1000:]

    print(f"\n[1] 正面关键词匹配（来自 {used_path}）:")
    for kw in POSITIVE:
        matches = [l.strip() for l in recent if kw in l]
        print(f"\n  关键词 '{kw}': {len(matches)} 处匹配")
        for m in matches[:3]:
            print(f"    - {m[:150]}")

    print(f"\n[2] 负面关键词匹配:")
    for kw in NEGATIVE:
        matches = [l.strip() for l in recent if kw in l]
        print(f"\n  关键词 '{kw}': {len(matches)} 处匹配")
        for m in matches[:5]:
            print(f"    - {m[:200]}")

    # 保存日志摘要
    out_file = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "_task1_log_summary.txt",
    )
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(f"日志文件: {used_path}\n")
        f.write(f"总行数: {len(all_lines)}\n")
        f.write("=" * 60 + "\n")
        f.write("最近 200 行:\n")
        f.write("=" * 60 + "\n")
        for l in all_lines[-200:]:
            f.write(l)
    print(f"\n[done] 日志摘要已保存到: {out_file}")

if __name__ == "__main__":
    main()
