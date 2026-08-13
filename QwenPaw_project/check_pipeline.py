# -*- coding: utf-8 -*-
"""检查记忆图谱抽取链路是否真正运行。"""
import os

def main():
    log = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\qwenpaw.log")
    if not os.path.exists(log):
        print("日志不存在")
        return
    content = open(log, "r", encoding="utf-8", errors="ignore").read()
    lines = content.split("\n")

    # 只看今天（8月11日）的记录
    today = [l for l in lines if "2026-08-11" in l]
    print(f"今日日志行数: {len(today)}")

    keywords = {
        "auto_memory 调用": ["auto_memory", "MemoryMiddleware", "flush_auto_memory"],
        "fast path": ["Fast path", "fast_path", "schedule_fast"],
        "slow path": ["Slow path", "slow_path", "adjudicat", "persist"],
        "episode 写入": ["episode", "Episode", "persist_episode"],
        "记忆搜索": ["Search:", "search_engine", "MemorySearch", "anchor"],
        "错误": ["ERROR", "Traceback", "Exception", "failed", "FAILED"],
        "GraphMemoryManager": ["GraphMemoryManager"],
    }

    for label, kws in keywords.items():
        hits = [l for l in today if any(k in l for k in kws)]
        print(f"\n=== {label}: {len(hits)} 条 ===")
        for h in hits[-8:]:
            print(f"  {h[:220]}")

    # 打印最后20行今日日志
    print("\n=== 今日日志最后 25 行 ===")
    for l in today[-25:]:
        print(f"  {l[:220]}")

if __name__ == "__main__":
    main()
