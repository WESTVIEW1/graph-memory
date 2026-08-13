# -*- coding: utf-8 -*-
"""PCMG-Lite v2 end-to-end experiment.

Validates:
  1. Fast path: boundary detection → grouped episode creation
  2. Slow path: scene-agnostic entity + atom extraction
  3. Adjudication: LLM-first ADD/UPDATE/DELETE/NOOP
  4. Topic assignment: MEMBER_OF edges
  5. 6 stable relation types: MENTIONS, MEMBER_OF, ABOUT, PRECEDES, CAUSES, SUPERSEDES
  6. Search: topic-first multi-stage retrieval
"""

import asyncio
import json
import os
import sys
import uuid

# Ensure project source takes priority
project_src = r'E:\平安银行\C端投顾\记忆\GraphMemory0808\QwenPaw_project'
sys.path.insert(0, project_src)

from qwenpaw.agents.memory.pcmg_lite.sqlite_db import SQLiteGraphDB
from qwenpaw.agents.memory.pcmg_lite.adjudicator import Adjudicator, AdjudicatorConfig
from qwenpaw.agents.memory.pcmg_lite.pipeline import MemoryPipeline
from qwenpaw.agents.memory.pcmg_lite.search_engine import SearchEngine

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

USER_ID = "test_user_01"
AGENT_ID = "test_bank_advisor"
SESSION_ID = "session_invest_01"

# API Key (read from file)
api_key_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "DS_api_key.txt")
try:
    with open(api_key_file, "r", encoding="utf-8") as f:
        API_KEY = f.read().strip()
        print(f"[CONFIG] API key loaded ({len(API_KEY)} chars)")
except Exception:
    API_KEY = ""
    print("[CONFIG] WARNING: No API key found, LLM disabled")

# ---------------------------------------------------------------------------
# LLM + Embedding helpers
# ---------------------------------------------------------------------------

import aiohttp
import hashlib
import numpy as np

async def llm_call(prompt: str) -> str:
    """Call DeepSeek API."""
    if not API_KEY:
        return "{}"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
        "max_tokens": 2048,
    }
    async with aiohttp.ClientSession() as session:
        async with session.post(
            "https://api.deepseek.com/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=aiohttp.ClientTimeout(total=90),
        ) as resp:
            data = await resp.json()
            if "choices" in data:
                return data["choices"][0]["message"]["content"]
            raise RuntimeError(f"LLM error: {data}")

DIM = 768

async def embed_fn(text: str) -> list:
    """Hash-based deterministic embedding."""
    vec = np.zeros(DIM)
    for i in range(DIM):
        h = hashlib.sha256(f"{text}:{i}:{DIM}".encode()).digest()
        vec[i] = (int.from_bytes(h[:4], 'big') / (2**32)) * 2 - 1
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()

# ---------------------------------------------------------------------------
# Test conversations (wider domain than just banking)
# ---------------------------------------------------------------------------

CONVERSATIONS = [
    # --- Investment & banking ---
    [
        {"role": "user", "content": "我最近有50万闲钱，想做一个比较稳健的投资规划，你有什么建议吗？"},
        {"role": "assistant", "content": "可以先了解一下您的风险偏好和投资期限。您能接受多大的波动？这笔钱大概多长时间不会用到？"},
        {"role": "user", "content": "我希望年化波动控制在10%以内，这笔钱3年内都不会动。我现在持有20万的货币基金和10万的沪深300ETF。"},
    ],
    # --- Health & lifestyle ---
    [
        {"role": "user", "content": "我最近开始跑步了，但是膝盖有点疼，有什么建议吗？"},
        {"role": "assistant", "content": "跑步膝盖疼可能是跑姿或跑鞋的问题。您跑了多久了？每周跑几次？"},
        {"role": "user", "content": "刚开始两周，每周跑3次，每次5公里。穿的是一双普通的运动鞋。另外我体重85公斤。"},
    ],
    # --- Career & education ---
    [
        {"role": "user", "content": "我在考虑要不要报一个在线数据分析课程，学费大概5000块。你觉得值得吗？"},
        {"role": "assistant", "content": "这取决于您的职业目标和当前技能水平。您现在是做什么工作的？学会数据分析后打算转行还是提升现有工作？"},
        {"role": "user", "content": "我是产品经理，已经会写SQL。想学Python做更深入的用户行为分析。公司也鼓励我们学习数据技能。"},
    ],
    # --- Travel ---
    [
        {"role": "user", "content": "我计划9月份去日本九州玩7天，预算2万块，有什么推荐路线吗？"},
        {"role": "assistant", "content": "九州是个很好的选择！您喜欢自然风光还是城市文化？是一个人还是和家人？"},
        {"role": "user", "content": "和爱人一起，她喜欢温泉和美食。我们之前去过东京和大阪，喜欢那边的小城市感觉。"},
    ],
    # --- Update scenario: investment preference change ---
    [
        {"role": "user", "content": "对了，关于之前那个50万投资的事，我重新考虑了一下。现在觉得可以承受更高一点的波动，年化15%以内都可以。因为最近升职了，收入增加了不少。"},
    ],
    # --- Delete scenario: cancel plan ---
    [
        {"role": "user", "content": "那个日本九州的旅行计划取消了，爱人公司临时有个项目，9月份走不开。我们先不去了。"},
    ],
    # --- New information in existing topic ---
    [
        {"role": "user", "content": "说到跑步，我上周买了一双亚瑟士的Kayano跑鞋，跑了一次感觉膝盖好多了。看来之前确实是因为鞋的问题。现在跑完5公里膝盖也不疼了。"},
    ],
]

# ---------------------------------------------------------------------------
# Main experiment
# ---------------------------------------------------------------------------

async def main():
    print("=" * 70)
    print("PCMG-Lite v2 端到端实验")
    print("=" * 70)

    # ---- Init ----
    db = SQLiteGraphDB()
    db.connect()

    adjudicator = Adjudicator(AdjudicatorConfig(
        exact_hash_match=True,
        min_confidence_add=0.3,
        candidate_top_k=5,
    ))

    pipeline = MemoryPipeline(
        db=db,
        adjudicator=adjudicator,
        embed_fn=embed_fn,
        llm_call=llm_call,
        fast_path_batch_size=5,
        boundary_timeout_minutes=30,
        boundary_max_messages=20,
    )

    search_engine = SearchEngine(
        db=db,
        embed_fn=embed_fn,
        llm_call=llm_call,
        beam_width=5,
        max_hops=2,
        top_k=10,
    )

    all_episode_ids = []

    # =====================================================================
    # Phase 1: Fast Path — Episode creation with boundary detection
    # =====================================================================
    print("\n" + "─" * 70)
    print("PHASE 1: Fast Path — Episode boundary detection")
    print("─" * 70)

    for i, conv in enumerate(CONVERSATIONS):
        ep_ids = await pipeline.fast_path(
            messages=conv,
            user_id=USER_ID,
            agent_id=AGENT_ID,
            session_id=SESSION_ID,
        )
        all_episode_ids.extend(ep_ids)

        # Get episode titles (if LLM generated them)
        for eid in ep_ids:
            ep = db.get_episode(eid)
            title = ep.get("title", "") if ep else ""
            msgs = len(conv)
            print(f"  [{i+1}] Episode {eid[:16]}... | {msgs} msgs → title: {title or '(pending slow path)'}")

    # Flush remaining
    rem_ids = await pipeline.flush_remaining(USER_ID, AGENT_ID, SESSION_ID)
    all_episode_ids.extend(rem_ids)

    print(f"\n  Total episodes created: {len(all_episode_ids)}")

    # =====================================================================
    # Phase 2: Slow Path — Entity + Atom extraction + adjudication
    # =====================================================================
    print("\n" + "─" * 70)
    print("PHASE 2: Slow Path — Entity + Atom extraction + Adjudication")
    print("─" * 70)

    for eid in all_episode_ids:
        print(f"\n  Processing {eid[:16]}...")
        result = await pipeline.slow_path(
            episode_id=eid,
            user_id=USER_ID,
            agent_id=AGENT_ID,
        )
        print(f"    Entities added: {result['entities_added']}")
        print(f"    Atoms: ADD={result['atoms']['added']} "
              f"UPDATE={result['atoms']['updated']} "
              f"DELETE={result['atoms']['deleted']} "
              f"NOOP={result['atoms']['noop']}")

    # =====================================================================
    # Phase 3: Verifying edge types (6 stable relations)
    # =====================================================================
    print("\n" + "─" * 70)
    print("PHASE 3: Verifying 6 stable relation types")
    print("─" * 70)

    edge_counts = {}
    for rel in ["MENTIONS", "MEMBER_OF", "ABOUT", "PRECEDES", "CAUSES", "SUPERSEDES",
                "HAS_CONTEXT", "DEBATES"]:
        edges = db.get_edges(rel_type=rel)
        edge_counts[rel] = len(edges)
        if edges:
            print(f"  {rel}: {len(edges)} edges")
            if len(edges) <= 3:
                for e in edges:
                    print(f"    {e['src_type']}:{e['src_id'][:12]} → {e['tgt_type']}:{e['tgt_id'][:12]} "
                          f"(w={e.get('weight',0):.2f})")
        else:
            print(f"  {rel}: 0 edges (none yet)")

    # =====================================================================
    # Phase 4: Entity distribution
    # =====================================================================
    print("\n" + "─" * 70)
    print("PHASE 4: Entity distribution (scene-agnostic types)")
    print("─" * 70)

    entities = db.get_entities(USER_ID, AGENT_ID)
    type_counts = {}
    for e in entities:
        et = e.get("entity_type", "unknown")
        type_counts[et] = type_counts.get(et, 0) + 1
    for et, cnt in sorted(type_counts.items(), key=lambda x: -x[1]):
        print(f"  {et}: {cnt} entities")
    print(f"  Total entities: {len(entities)}")

    # =====================================================================
    # Phase 5: Topic distribution
    # =====================================================================
    print("\n" + "─" * 70)
    print("PHASE 5: Topic distribution")
    print("─" * 70)

    topics = db.get_topics(USER_ID, AGENT_ID)
    for t in topics:
        e_count = len(db.get_topic_entities(t["id"]))
        print(f"  {t.get('name','?')} (entities: {e_count}, summary: {t.get('summary','')[:50]}...)")
    print(f"  Total topics: {len(topics)}")

    # =====================================================================
    # Phase 6: Topic-first search
    # =====================================================================
    print("\n" + "─" * 70)
    print("PHASE 6: Topic-first search (multi-domain)")
    print("─" * 70)

    queries = [
        ("投资风险偏好", "投资类查询"),
        ("跑步膝盖疼怎么改善", "运动/健康类查询"),
        ("学什么技能提升职业", "职业/教育类查询"),
        ("日本旅行计划", "旅行类查询"),
        ("用户有哪些已取消的计划", "全局查询"),
    ]

    for query, desc in queries:
        print(f"\n  Query [{desc}]: \"{query}\"")
        result = await search_engine.search(
            query=query,
            user_id=USER_ID,
            agent_id=AGENT_ID,
        )

        # Show matched topics
        mt = result.get("matched_topics", [])
        if mt:
            names = [t.get("name", "?") for t in mt]
            print(f"    Topics matched: {names}")

        # Show top results
        results = result.get("results", [])
        for i, r in enumerate(results[:3]):
            score = r.get("_final_score", r.get("_rrf_score", 0))
            pred = r.get("predicate", "")
            obj = r.get("object_value", "") or r.get("object_id", "")
            print(f"    [{i+1}] score={score:.3f} | {pred} → {obj}")

        # Show answer (LLM synthesis)
        answer = result.get("answer", "")
        if answer:
            print(f"    Answer: {answer[:120]}...")

    # =====================================================================
    # Phase 7: Atom statistics
    # =====================================================================
    print("\n" + "─" * 70)
    print("PHASE 7: Memory Atom statistics")
    print("─" * 70)

    # Count atoms by status
    for status in ["active", "superseded", "tombstoned"]:
        c = db._conn.execute(
            "SELECT COUNT(*) FROM memory_atom WHERE status=? AND user_id=?",
            (status, USER_ID),
        )
        count = c.fetchone()[0]
        if count > 0:
            print(f"  {status}: {count} atoms")

    # Top predicates
    c = db._conn.execute(
        "SELECT predicate, COUNT(*) as cnt FROM memory_atom WHERE user_id=? GROUP BY predicate ORDER BY cnt DESC LIMIT 10",
        (USER_ID,),
    )
    print("  Top predicates:")
    for row in c.fetchall():
        print(f"    {row[0][:60]}: {row[1]}")

    # Importance distribution
    c = db._conn.execute(
        "SELECT AVG(importance), MIN(importance), MAX(importance) FROM memory_atom WHERE user_id=? AND status='active'",
        (USER_ID,),
    )
    row = c.fetchone()
    print(f"  Importance: avg={row[0]:.1f} min={row[1]} max={row[2]}")

    # Confidence distribution
    c = db._conn.execute(
        "SELECT AVG(confidence), MIN(confidence), MAX(confidence) FROM memory_atom WHERE user_id=? AND status='active'",
        (USER_ID,),
    )
    row = c.fetchone()
    print(f"  Confidence: avg={row[0]:.2f} min={row[1]:.2f} max={row[2]:.2f}")

    # =====================================================================
    # Summary
    # =====================================================================
    print("\n" + "=" * 70)
    print("EXPERIMENT COMPLETE")
    print("=" * 70)

    c = db._conn.execute(
        "SELECT COUNT(*), SUM(processed) FROM episode WHERE user_id=?",
        (USER_ID,),
    )
    ep_total, ep_processed = c.fetchone()
    print(f"  Episodes: {ep_total} ({ep_processed} processed)")

    c = db._conn.execute(
        "SELECT COUNT(*) FROM memory_atom WHERE user_id=? AND status='active'",
        (USER_ID,),
    )
    print(f"  Active atoms: {c.fetchone()[0]}")

    c = db._conn.execute("SELECT COUNT(*) FROM memory_edge WHERE status='active'")
    print(f"  Active edges: {c.fetchone()[0]}")

    c = db._conn.execute("SELECT COUNT(*) FROM entity")
    print(f"  Entities: {c.fetchone()[0]}")

    c = db._conn.execute("SELECT COUNT(*) FROM topic WHERE status='active'")
    print(f"  Topics: {c.fetchone()[0]}")

    print(f"\n  Relations present: {[k for k,v in edge_counts.items() if v > 0]}")
    print(f"  Relations missing: {[k for k,v in edge_counts.items() if v == 0]}")

    db.close()
    print("\nDone.")


if __name__ == "__main__":
    asyncio.run(main())
