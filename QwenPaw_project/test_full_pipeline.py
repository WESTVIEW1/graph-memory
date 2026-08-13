# -*- coding: utf-8 -*-
"""端到端验证：配置加载 -> auto_memory -> fast path -> 数据库写入。

注意：必须从工作区根目录运行，模拟服务器实际环境：
    cd E:\\平安银行\\C端投顾\\记忆\\GraphMemory0808
    python QwenPaw_project\\test_full_pipeline.py
"""
import asyncio
import os
import sys

def main():
    print("=" * 60)
    print("QwenPaw 记忆图谱 - 全链路验证")
    print("=" * 60)

    # 1. 检查配置加载
    from qwenpaw.config.config import load_agent_config
    cfg = load_agent_config("default")
    running = cfg.running
    gmc = getattr(running, "graph_memory_config", None)
    backend = getattr(running, "memory_manager_backend", None)
    print(f"\n[1] memory_manager_backend = {backend}")
    print(f"[1] graph_memory_config    = {'PRESENT' if gmc else 'MISSING!'}")

    # 2. 启动 GraphMemoryManager
    from qwenpaw.agents.memory.graph_memory_manager import GraphMemoryManager
    workdir = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default")
    mm = GraphMemoryManager(working_dir=workdir, agent_id="default")
    asyncio.run(mm.start())

    cfg2 = mm._config
    print(f"\n[2] manager._config = {cfg2 is not None}")
    if cfg2:
        print(f"[2] db_path = {getattr(cfg2, 'sqlite_db_path', 'N/A')}")
        print(f"[2] enabled = {getattr(cfg2, 'enabled', 'N/A')}")
        print(f"[2] llm_api_key set = {bool(getattr(cfg2, 'llm_api_key', ''))}")
    print(f"[2] manager._db = {type(mm._db).__name__}")
    print(f"[2] manager._pipeline = {mm._pipeline is not None}")
    print(f"[2] manager._llm_call = {mm._llm_call is not None}")

    # 3. 构造消息并调用 auto_memory
    from agentscope.message import Msg

    msg = Msg(
        name="user",
        role="user",
        content=[{"type": "text", "text": "我叫李雷，在平安银行工作，喜欢研究记忆图谱技术。"}],
    )
    msg.metadata = {"qwenpaw_tag": "external_user_query"}  # 模拟外部用户消息

    print(f"\n[3] 构造测试消息: id={msg.id}, role={msg.role}")

    async def run():
        print("[3] 调用 auto_memory ...")
        await mm.auto_memory([msg])
        # 等待 fast path 后台任务
        if mm._pending_add_tasks:
            print(f"[3] 等待 {len(mm._pending_add_tasks)} 个后台任务 ...")
            await asyncio.gather(*list(mm._pending_add_tasks), return_exceptions=True)
        if mm._slow_path_task and not mm._slow_path_task.done():
            try:
                await asyncio.wait_for(mm._slow_path_task, timeout=90)
            except asyncio.TimeoutError:
                print("[3] slow path 超时（LLM 抽取慢，可接受）")
            except Exception as e:
                print(f"[3] slow path 异常: {e}")
        print("[3] auto_memory 完成")

    asyncio.run(run())

    # 4. 检查数据库
    print("\n[4] 数据库检查:")
    db = mm._db
    conn = getattr(db, "_conn", None)
    if conn is None and hasattr(db, "_connect"):
        # 尝试获取连接
        pass
    if conn:
        for table in ["episode", "entity", "memory_atom", "topic", "edge"]:
            try:
                cnt = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                print(f"    {table}: {cnt} 行")
            except Exception as e:
                print(f"    {table}: ERROR {e}")
    else:
        # 直接查 sqlite 文件
        import sqlite3
        db_path = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default\memory_graph.db")
        if os.path.exists(db_path):
            c2 = sqlite3.connect(db_path)
            for table in ["episode", "entity", "memory_atom", "topic", "edge"]:
                try:
                    cnt = c2.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                    print(f"    {table}: {cnt} 行")
                except Exception as e:
                    print(f"    {table}: ERROR {e}")
            c2.close()
        else:
            print(f"    DB 文件不存在: {db_path}")

    asyncio.run(mm.close())

    print("\n" + "=" * 60)
    print("验证完成")
    print("=" * 60)

if __name__ == "__main__":
    main()
