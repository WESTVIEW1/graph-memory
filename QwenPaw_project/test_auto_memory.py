# -*- coding: utf-8 -*-
"""手动测试 GraphMemoryManager.auto_memory 完整链路。"""
import asyncio
import os
import sys

def main():
    workdir = os.path.expandvars(r"%USERPROFILE%\.qwenpaw\workspaces\default")
    from qwenpaw.agents.memory.graph_memory_manager import GraphMemoryManager

    mm = GraphMemoryManager(working_dir=workdir, agent_id="default")
    asyncio.run(mm.start())
    print("config loaded:", mm._config is not None)
    print("db:", type(mm._db).__name__)
    print("pipeline:", mm._pipeline is not None)
    print("llm_call:", mm._llm_call is not None)

    # 构造一条测试消息
    from agentscope.message import Msg
    test_msg = Msg(
        name="user",
        role="user",
        content="我叫张三，是平安银行的客户，我喜欢稳健型理财，每个月会存5000元到余额宝。",
    )

    async def run():
        await mm.auto_memory([test_msg])
        # 等待后台任务完成
        if mm._pending_add_tasks:
            await asyncio.gather(*list(mm._pending_add_tasks), return_exceptions=True)
        if mm._slow_path_task:
            try:
                await asyncio.wait_for(mm._slow_path_task, timeout=60)
            except asyncio.TimeoutError:
                print("[!] slow path timed out (LLM 抽取可能很慢)")

    asyncio.run(run())

    # 检查数据库
    db = mm._db
    if hasattr(db, "_conn") and db._conn:
        conn = db._conn
        for table in ["episode", "entity", "memory_atom", "topic", "edge"]:
            try:
                cnt = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                print(f"  {table}: {cnt} rows")
            except Exception as e:
                print(f"  {table}: ERROR {e}")

    asyncio.run(mm.close())

if __name__ == "__main__":
    main()
