# -*- coding: utf-8 -*-
"""验证当前运行中的 QwenPaw 是否为工作区代码 + 记忆图谱状态。"""
import json
import os
import sqlite3
import urllib.request

def main():
    print("=" * 60)
    print("QwenPaw 运行时验证")
    print("=" * 60)

    # 1. 服务器健康
    try:
        r = urllib.request.urlopen("http://localhost:9080/api/agents/default", timeout=5)
        d = json.load(r)
        run = d.get("running", {})
        backend = run.get("memory_manager_backend")
        gmc = run.get("graph_memory_config")
        print(f"\n[1] API memory_manager_backend = {backend}")
        print(f"[1] API graph_memory_config = {'PRESENT' if gmc else 'MISSING'}")
        if gmc:
            print(f"[1]   sqlite_db_path = {gmc.get('sqlite_db_path')}")
            print(f"[1]   llm_api_key set = {bool(gmc.get('llm_api_key'))}")
            print(f"[1]   llm_model = {gmc.get('llm_model')}")
            print(f"[1]   enabled = {gmc.get('enabled')}")
    except Exception as e:
        print(f"[1] 服务器未响应: {e}")

    # 2. 记忆图谱数据库
    db_path = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default\memory_graph.db")
    print(f"\n[2] 记忆图谱数据库: {db_path}")
    if os.path.exists(db_path):
        print(f"[2] 大小: {os.path.getsize(db_path):,} bytes")
        conn = sqlite3.connect(db_path)
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        for (t,) in tables:
            cnt = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            print(f"[2]   {t}: {cnt} 行")
        conn.close()
    else:
        print("[2] 不存在!")

    # 3. 前端 JS
    try:
        r = urllib.request.urlopen("http://localhost:9080/assets/index-CfpiNiXc.js", timeout=5)
        js = r.read().decode("utf-8", "ignore")
        print(f"\n[3] 前端 JS 包含 pcmg_graph: {'YES' if 'pcmg_graph' in js else 'NO'}")
    except Exception as e:
        print(f"\n[3] 前端读取失败: {e}")

    # 4. 确认日志中的源码路径
    log = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\qwenpaw.log")
    if os.path.exists(log):
        content = open(log, "r", encoding="utf-8", errors="ignore").read()
        lines = content.split("\n")
        # 找最新的 QwenPaw_project 路径日志
        ws_lines = [l for l in lines if "QwenPaw_project" in l and ("GraphMemoryManager" in l or "SQLiteGraphDB" in l or "STATIC_DIR" in l)]
        print(f"\n[4] 日志中工作区路径记录 ({len(ws_lines)} 条):")
        for l in ws_lines[-3:]:
            print(f"    {l[:160]}")

    print("\n" + "=" * 60)
    print("验证完成")
    print("=" * 60)

if __name__ == "__main__":
    main()
