# -*- coding: utf-8 -*-
"""检查 QwenPaw 日志中记忆图谱相关的记录。"""
import os

def main():
    log = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\qwenpaw.log")
    print("日志文件:", log)
    print("存在:", os.path.exists(log))
    if not os.path.exists(log):
        print("日志不存在，检查其他位置...")
        # 检查工作区
        for alt in [
            r"%USERPROFILE%\.qwenpaw\logs",
            r"%LOCALAPPDATA%\qwenpaw",
        ]:
            p = os.path.expandvars(alt)
            if os.path.isdir(p):
                print(f"  {p}: {os.listdir(p)[-5:]}")
        return

    size = os.path.getsize(log)
    print(f"大小: {size:,} bytes")
    content = open(log, "r", encoding="utf-8", errors="ignore").read()
    print(f"总行数: {content.count(chr(10))}")

    keywords = [
        "GraphMemoryManager",
        "graph_memory",
        "Fast path",
        "fast_path",
        "Slow path",
        "slow_path",
        "pcmg",
        "Episode",
        "episode",
        "memory_atom",
        "MemoryPipeline",
        "SQLiteGraphDB",
        "memory_search",
        "auto_memory",
        "memory_manager",
    ]

    print("\n--- 关键词命中 ---")
    found = False
    for kw in keywords:
        idx = content.find(kw)
        if idx >= 0:
            found = True
            # 打印该关键词附近内容
            start = max(0, idx - 100)
            end = min(len(content), idx + 200)
            snippet = content[start:end].replace("\n", " | ")
            snippet = snippet.encode("ascii", "replace").decode("ascii")
            print(f"\n[{kw}] @{idx}")
            print(f"  ...{snippet}...")

    if not found:
        print("  没有任何记忆相关的日志记录！")

    # 打印最后 50 行看看有什么
    lines = content.split("\n")
    print("\n--- 日志末尾 30 行 ---")
    for line in lines[-30:]:
        if line.strip():
            print(" ", line[:200])

if __name__ == "__main__":
    main()
