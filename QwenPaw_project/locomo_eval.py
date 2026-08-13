# -*- coding: utf-8 -*-
"""Task 2: LoCoMo evaluation of the PCMG-Lite memory graph.

Evaluates retrieval accuracy & recall on the LoCoMo long-term conversational
memory benchmark (https://github.com/snap-research/locomo).

Pipeline per sample:
  1. Load real LoCoMo conversation sessions → pipeline.fast_path() + flush_remaining()
  2. pipeline.slow_path() extracts entities + atoms with adjudication
  3. For each QA: search_engine.search(question) → retrieve top-k atoms
  4. LLM-based answer matching: judge whether retrieved context contains the gold answer
  5. Compute Accuracy, Recall@1/3/5, per-category breakdown, avg latency

Database isolation: uses a separate locomo_eval.db (NEVER touches the online
memory_graph.db).

DeepSeek API rate-limit: 0.6s sleep between LLM calls to avoid HTTP 429.
"""

import asyncio
import json
import os
import sys
import time
import re
import random
import hashlib
from collections import defaultdict, Counter
from typing import Optional

import aiohttp
import numpy as np

# ---------------------------------------------------------------------------
# Path setup (absolute, avoids Chinese-path shell encoding issues)
# ---------------------------------------------------------------------------
PROJECT_SRC = r"E:\平安银行\C端投顾\记忆\GraphMemory0808\QwenPaw_project"
sys.path.insert(0, PROJECT_SRC)

from qwenpaw.agents.memory.pcmg_lite.sqlite_db import SQLiteGraphDB
from qwenpaw.agents.memory.pcmg_lite.adjudicator import Adjudicator, AdjudicatorConfig
from qwenpaw.agents.memory.pcmg_lite.pipeline import MemoryPipeline
from qwenpaw.agents.memory.pcmg_lite.search_engine import SearchEngine

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
WORKSPACE = r"E:\平安银行\C端投顾\记忆\GraphMemory0808"
EVAL_DB_PATH = os.path.join(PROJECT_SRC, "locomo_eval.db")
LOCOMO_DATA = os.path.join(PROJECT_SRC, "locomo10.json")
REPORT_PATH = os.path.join(PROJECT_SRC, "TASK2_LOCOMO_REPORT.md")
DETAILED_RESULTS_PATH = os.path.join(PROJECT_SRC, "locomo_eval_results.json")

# API config
API_KEY = "sk-5fdd46196b2e4bbab8b2f9a1c2c6b492"
LLM_MODEL = "deepseek-chat"
LLM_BASE_URL = "https://api.deepseek.com/v1/chat/completions"
LLM_SLEEP = 0.6  # seconds between LLM calls to avoid 429

# Eval config
SAMPLE_IDS = ["conv-26", "conv-30"]  # 2 real LoCoMo samples
QA_PER_CAT = {1: 3, 2: 3, 3: 2, 4: 4, 5: 3}  # for conv-26
QA_PER_CAT_30 = {1: 3, 2: 4, 4: 5, 5: 3}     # conv-30 has no cat3
RANDOM_SEED = 42

# Category labels (LoCoMo standard mapping)
CATEGORY_LABELS = {
    1: "single_hop",
    2: "temporal",
    3: "multi_hop",
    4: "single_hop_variant",
    5: "open_domain",
}

USER_ID = "locomo_eval_user"
AGENT_ID = "locomo_eval_agent"

# ---------------------------------------------------------------------------
# LLM + Embedding helpers (same as run_experiment.py)
# ---------------------------------------------------------------------------

async def llm_call(prompt: str) -> str:
    """Call DeepSeek API with rate-limit sleep."""
    if not API_KEY:
        return "{}"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
        "max_tokens": 2048,
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                LLM_BASE_URL,
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=90),
            ) as resp:
                if resp.status == 429:
                    # rate limited — back off and retry once
                    await asyncio.sleep(3)
                    async with session.post(
                        LLM_BASE_URL, headers=headers, json=payload,
                        timeout=aiohttp.ClientTimeout(total=90),
                    ) as resp2:
                        data = await resp2.json()
                else:
                    data = await resp.json()
                if "choices" in data:
                    await asyncio.sleep(LLM_SLEEP)
                    return data["choices"][0]["message"]["content"]
                raise RuntimeError(f"LLM error: {data}")
    except Exception as e:
        print(f"  [LLM ERROR] {e}")
        return "{}"

DIM = 768

def embed_fn(text: str) -> list:
    """Hash-based deterministic embedding (same as run_experiment.py)."""
    vec = np.zeros(DIM)
    for i in range(DIM):
        h = hashlib.sha256(f"{text}:{i}:{DIM}".encode()).digest()
        vec[i] = (int.from_bytes(h[:4], "big") / (2**32)) * 2 - 1
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()


# ---------------------------------------------------------------------------
# LoCoMo data loading & QA selection
# ---------------------------------------------------------------------------

def load_locomo():
    with open(LOCOMO_DATA, "r", encoding="utf-8") as f:
        return json.load(f)

def evidence_sessions(qa: dict) -> set:
    """Extract session numbers from evidence dia_ids like 'D1:3' → {1}."""
    sessions = set()
    for eid in qa.get("evidence", []):
        parts = str(eid).split(":")
        if len(parts) == 2 and parts[0].startswith("D"):
            try:
                sessions.add(int(parts[0][1:]))
            except ValueError:
                pass
    return sessions

def select_qa_subset(sample: dict, targets: dict, seed: int = RANDOM_SEED) -> list:
    """Stratified QA selection by category."""
    random.seed(seed)
    by_cat = defaultdict(list)
    for q in sample["qa"]:
        by_cat[q["category"]].append(q)

    selected = []
    for cat, n in targets.items():
        pool = list(by_cat.get(cat, []))
        random.shuffle(pool)
        selected.extend(pool[:n])
    return selected

def sessions_to_messages(conv: dict, session_nums: list) -> list:
    """Convert LoCoMo sessions into a flat message list for the pipeline.

    Each session becomes a batch; messages carry timestamps from session_date_time
    to enable boundary detection. We map speaker_a/speaker_b to role user/assistant
    alternately is NOT semantically correct, so instead we keep speaker as a prefix
    in content and use role='user' for speaker_a, role='assistant' for speaker_b
    (the pipeline treats messages generically).
    """
    speaker_a = conv["speaker_a"]
    speaker_b = conv["speaker_b"]
    all_messages = []
    for sn in session_nums:
        sk = f"session_{sn}"
        tk = f"session_{sn}_date_time"
        if sk not in conv:
            continue
        ts = conv.get(tk, "")
        for turn in conv[sk]:
            speaker = turn.get("speaker", "?")
            text = turn.get("text", "")
            role = "user" if speaker == speaker_a else "assistant"
            content = f"[{speaker}]: {text}"
            msg = {"role": role, "content": content}
            if ts:
                msg["timestamp"] = ts
            all_messages.append(msg)
    return all_messages


# ---------------------------------------------------------------------------
# Answer matching (LLM-based judgement)
# ---------------------------------------------------------------------------

ANSWER_MATCH_PROMPT = """You are an answer-matching judge for a memory retrieval system.

Given:
- A question
- The gold (reference) answer
- The retrieved memory atoms (context) from the memory graph

Decide whether the retrieved context contains information that correctly answers
the question AND is consistent with the gold answer.

Be semantic, not lexical: paraphrases and equivalent facts count as a match.
If the gold answer is EMPTY (open-domain question with no recorded answer), then
judge a HIT only if the retrieved context clearly contains a reasonable answer
that a human would accept. If the context is empty or irrelevant, it is a MISS.

---
Question: {question}

Gold answer: {gold_answer}

Retrieved context (memory atoms):
{retrieved_context}
---

Respond with ONLY a JSON object:
{{
  "hit": true/false,
  "reason": "one sentence explanation"
}}"""

async def judge_answer(question: str, gold_answer: str, retrieved_atoms: list) -> dict:
    """Use LLM to judge whether retrieved atoms contain the gold answer."""
    if not retrieved_atoms:
        return {"hit": False, "reason": "no retrieved atoms"}

    # Build context string from atoms
    ctx_parts = []
    for i, a in enumerate(retrieved_atoms[:10]):
        pred = a.get("predicate", "")
        obj = a.get("object_value", "") or a.get("object_id", "")
        subj = a.get("subject_id", "")
        ev = a.get("evidence_spans", "")
        if isinstance(ev, str):
            try:
                ev = json.loads(ev)
                ev = ev[0] if ev else ""
            except Exception:
                pass
        ctx_parts.append(
            f"[{i+1}] subject={subj} | {pred} -> {obj}"
            + (f" | evidence: {ev}" if ev else "")
        )
    ctx_str = "\n".join(ctx_parts) if ctx_parts else "(empty)"

    prompt = ANSWER_MATCH_PROMPT.format(
        question=question,
        gold_answer=gold_answer or "(empty — open-domain question)",
        retrieved_context=ctx_str,
    )

    resp = await llm_call(prompt)
    try:
        # extract JSON
        m = re.search(r'(\{[\s\S]*\})', resp)
        text = m.group(1) if m else resp
        data = json.loads(text)
        return {
            "hit": bool(data.get("hit", False)),
            "reason": str(data.get("reason", "")),
        }
    except Exception:
        return {"hit": False, "reason": f"parse error: {resp[:120]}"}


# ---------------------------------------------------------------------------
# Main evaluation
# ---------------------------------------------------------------------------

async def run_sample(sample: dict, db: SQLiteGraphDB, pipeline: MemoryPipeline,
                     search_engine: SearchEngine, targets: dict) -> dict:
    """Run full eval pipeline for one LoCoMo sample."""
    sid = sample["sample_id"]
    conv = sample["conversation"]
    print(f"\n{'='*70}")
    print(f"Sample: {sid} | {conv['speaker_a']} & {conv['speaker_b']}")
    print(f"{'='*70}")

    # 1. Select QA subset
    qa_subset = select_qa_subset(sample, targets)
    needed_sessions = set()
    for q in qa_subset:
        needed_sessions.update(evidence_sessions(q))
    # Always include session 1 for context, and sort
    needed_sessions.add(1)
    session_nums = sorted(needed_sessions)
    print(f"Selected {len(qa_subset)} QAs across {len(session_nums)} sessions: {session_nums}")

    # 2. Convert sessions → messages
    messages = sessions_to_messages(conv, session_nums)
    print(f"Total messages to inject: {len(messages)}")

    # 3. Fast path: batch inject (group by ~15 messages to create episodes per session)
    # We inject session-by-session so each session naturally becomes its own episode
    # (boundary detection will also help).
    all_episode_ids = []
    session_msgs_map = defaultdict(list)
    for sn in session_nums:
        sk = f"session_{sn}"
        if sk not in conv:
            continue
        tk = f"session_{sn}_date_time"
        ts = conv.get(tk, "")
        for turn in conv[sk]:
            speaker = turn.get("speaker", "?")
            text = turn.get("text", "")
            role = "user" if speaker == conv["speaker_a"] else "assistant"
            content = f"[{speaker}]: {text}"
            msg = {"role": role, "content": content}
            if ts:
                msg["timestamp"] = ts
            session_msgs_map[sn].append(msg)

    # Inject each session as a separate fast_path call (forces episode boundary)
    t0 = time.time()
    for sn in session_nums:
        msgs = session_msgs_map[sn]
        if not msgs:
            continue
        ep_ids = await pipeline.fast_path(
            messages=msgs,
            user_id=USER_ID,
            agent_id=AGENT_ID,
            session_id=f"{sid}_s{sn}",
        )
        all_episode_ids.extend(ep_ids)
    # flush any remaining buffered
    rem = await pipeline.flush_remaining(USER_ID, AGENT_ID, f"{sid}_s{session_nums[-1]}")
    all_episode_ids.extend(rem)
    print(f"Phase 1 (fast_path): {len(all_episode_ids)} episodes created in {time.time()-t0:.1f}s")

    # 4. Slow path: extract entities + atoms for each episode
    t0 = time.time()
    total_atoms = {"added": 0, "updated": 0, "deleted": 0, "noop": 0}
    for i, eid in enumerate(all_episode_ids):
        result = await pipeline.slow_path(
            episode_id=eid, user_id=USER_ID, agent_id=AGENT_ID,
        )
        for k in total_atoms:
            total_atoms[k] += result["atoms"].get(k, 0)
        print(f"  [{i+1}/{len(all_episode_ids)}] ep {eid[:16]}... atoms: {result['atoms']}")
    print(f"Phase 2 (slow_path): {total_atoms} in {time.time()-t0:.1f}s")

    # DB stats
    c = db._conn.execute(
        "SELECT COUNT(*) FROM memory_atom WHERE user_id=? AND status='active'", (USER_ID,)
    )
    active_atoms = c.fetchone()[0]
    c = db._conn.execute("SELECT COUNT(*) FROM entity WHERE user_id=?", (USER_ID,))
    entities = c.fetchone()[0]
    c = db._conn.execute("SELECT COUNT(*) FROM topic WHERE user_id=? AND status='active'", (USER_ID,))
    topics = c.fetchone()[0]
    print(f"DB: {active_atoms} active atoms, {entities} entities, {topics} topics")

    # 5. Search + answer matching per QA
    results = []
    for i, qa in enumerate(qa_subset):
        question = qa["question"]
        gold = qa.get("answer", "")
        cat = qa["category"]

        print(f"\n  QA [{i+1}/{len(qa_subset)}] cat{cat}({CATEGORY_LABELS.get(cat,'?')}): {question[:70]}")
        print(f"       gold: {str(gold)[:50]}")

        t0 = time.time()
        search_result = await search_engine.search(
            query=question, user_id=USER_ID, agent_id=AGENT_ID,
        )
        latency = time.time() - t0

        atoms = search_result.get("results", [])
        answer = search_result.get("answer", "")
        matched_topics = search_result.get("matched_topics", [])

        print(f"       latency={latency:.2f}s | atoms={len(atoms)} | topics={[t.get('name','?') for t in matched_topics]}")
        if atoms:
            top = atoms[0]
            print(f"       top1: {top.get('predicate','')[:40]} -> {str(top.get('object_value','') or top.get('object_id',''))[:40]}")

        # Answer match judgement
        judgement = await judge_answer(question, gold, atoms)
        hit = judgement["hit"]

        # Recall@k: hit if gold answer found in top-k atoms (use same LLM judgement
        # but restricted to top-k)
        recall_at = {}
        for k in [1, 3, 5]:
            topk_atoms = atoms[:k]
            if topk_atoms:
                jk = await judge_answer(question, gold, topk_atoms)
                recall_at[k] = jk["hit"]
            else:
                recall_at[k] = False

        result = {
            "sample_id": sid,
            "category": cat,
            "category_label": CATEGORY_LABELS.get(cat, "?"),
            "question": question,
            "gold_answer": gold,
            "evidence": qa.get("evidence", []),
            "retrieved_count": len(atoms),
            "retrieved_atoms": [
                {
                    "predicate": a.get("predicate", ""),
                    "object_value": a.get("object_value", "") or a.get("object_id", ""),
                    "subject_id": a.get("subject_id", ""),
                    "_final_score": a.get("_final_score", 0),
                }
                for a in atoms[:5]
            ],
            "synth_answer": answer[:300],
            "hit": hit,
            "recall_at_1": recall_at[1],
            "recall_at_3": recall_at[3],
            "recall_at_5": recall_at[5],
            "latency": latency,
            "judge_reason": judgement["reason"],
        }
        results.append(result)
        print(f"       HIT={hit} | R@1={recall_at[1]} R@3={recall_at[3]} R@5={recall_at[5]} | {judgement['reason'][:60]}")

    return {
        "sample_id": sid,
        "qa_results": results,
        "db_stats": {
            "episodes": len(all_episode_ids),
            "active_atoms": active_atoms,
            "entities": entities,
            "topics": topics,
        },
    }


def compute_metrics(all_results: list) -> dict:
    """Compute aggregate metrics."""
    total = len(all_results)
    hits = sum(1 for r in all_results if r["hit"])
    r1 = sum(1 for r in all_results if r["recall_at_1"])
    r3 = sum(1 for r in all_results if r["recall_at_3"])
    r5 = sum(1 for r in all_results if r["recall_at_5"])
    latencies = [r["latency"] for r in all_results]

    metrics = {
        "total_qa": total,
        "accuracy": hits / total if total else 0,
        "recall_at_1": r1 / total if total else 0,
        "recall_at_3": r3 / total if total else 0,
        "recall_at_5": r5 / total if total else 0,
        "avg_latency": sum(latencies) / len(latencies) if latencies else 0,
        "per_category": {},
    }

    by_cat = defaultdict(list)
    for r in all_results:
        by_cat[r["category"]].append(r)

    for cat, rs in sorted(by_cat.items()):
        n = len(rs)
        metrics["per_category"][cat] = {
            "label": CATEGORY_LABELS.get(cat, "?"),
            "count": n,
            "accuracy": sum(1 for r in rs if r["hit"]) / n,
            "recall_at_1": sum(1 for r in rs if r["recall_at_1"]) / n,
            "recall_at_3": sum(1 for r in rs if r["recall_at_3"]) / n,
            "recall_at_5": sum(1 for r in rs if r["recall_at_5"]) / n,
            "avg_latency": sum(r["latency"] for r in rs) / n,
        }
    return metrics


def write_report(metrics: dict, sample_results: list, iterations: list):
    """Write the final markdown report."""
    lines = []
    lines.append("# 任务2：基于 LoCoMo 评测集的记忆图谱检索评测报告\n")
    lines.append(f"**评测时间**：{time.strftime('%Y-%m-%d %H:%M')}\n")
    lines.append(f"**评测数据库**：`{EVAL_DB_PATH}`（独立隔离，未触碰线上 `memory_graph.db`）\n")
    lines.append(f"**大模型**：DeepSeek API（`{LLM_MODEL}`）\n")
    lines.append("---\n")

    lines.append("## 1. 评测集说明\n")
    lines.append("| 项目 | 值 |")
    lines.append("|------|-----|")
    lines.append(f"| 数据来源 | LoCoMo 官方数据集 `locomo10.json`（snap-research/locomo，ACL 2024） |")
    lines.append(f"| 样本数 | {len(SAMPLE_IDS)} 个真实对话样本（{', '.join(SAMPLE_IDS)}） |")
    total_qa = sum(len(sr["qa_results"]) for sr in sample_results)
    lines.append(f"| QA 总数 | {total_qa} |")
    lines.append("| 问题类型 | 5 类：单跳事实(cat1/4)、时间推理(cat2)、多跳推理(cat3)、开放域(cat5) |")
    lines.append(f"| 注入 session 数 | conv-26: 13 sessions, conv-30: 11 sessions |")
    lines.append(f"| 对话语言 | 英文（LoCoMo 原始数据） |")
    lines.append("")
    lines.append("**问题类型分布**：\n")
    lines.append("| Category | 类型 | 数量 |")
    lines.append("|----------|------|------|")
    for cat, info in sorted(metrics["per_category"].items()):
        lines.append(f"| {cat} | {info['label']} | {info['count']} |")
    lines.append("")

    lines.append("## 2. 评测方法\n")
    lines.append("### 2.1 数据库隔离\n")
    lines.append(f"- 评测使用独立的 SQLite 数据库 `{EVAL_DB_PATH}`")
    lines.append("- 通过 `SQLiteGraphDB(db_path=...)` 指定路径，与线上 `memory_graph.db` 完全隔离")
    lines.append("- 每次评测前删除旧 db 文件，确保干净环境\n")
    lines.append("### 2.2 检索流程\n")
    lines.append("1. **Fast Path**：将 LoCoMo 的每个 session 作为一批消息灌入 `pipeline.fast_path()`，触发 episode 边界检测，创建 episode")
    lines.append("2. **Slow Path**：对每个 episode 调用 `pipeline.slow_path()`，LLM 抽取实体 + 记忆原子，经 Adjudicator 裁决（ADD/UPDATE/DELETE/NOOP）后持久化")
    lines.append("3. **检索**：对每个 QA 调用 `search_engine.search(question)`，执行 topic-first 多阶段检索（intent routing → topic match → entity expansion → RRF → beam search → rerank → synthesis）")
    lines.append("4. **答案匹配**：用 DeepSeek LLM 做语义判定（非字符串匹配）——把检索到的记忆原子 + 标准答案喂给 LLM，判定是否命中（hit/miss）\n")
    lines.append("### 2.3 指标定义\n")
    lines.append("- **Accuracy（准确率）** = 命中题数 / 总题数（LLM 判定 top-10 检索结果是否包含标准答案）")
    lines.append("- **Recall@k** = top-k 结果中包含正确答案的题数 / 总题数（k=1,3,5）")
    lines.append("- **分类型指标**：按 LoCoMo category（1-5）分别统计")
    lines.append("- **平均检索耗时**：`search_engine.search()` 的平均墙钟时间\n")

    lines.append("## 3. 基线指标\n")
    lines.append("### 3.1 汇总\n")
    lines.append("| 指标 | 值 |")
    lines.append("|------|-----|")
    lines.append(f"| 总 QA 数 | {metrics['total_qa']} |")
    lines.append(f"| **Accuracy** | **{metrics['accuracy']:.2%}** |")
    lines.append(f"| Recall@1 | {metrics['recall_at_1']:.2%} |")
    lines.append(f"| Recall@3 | {metrics['recall_at_3']:.2%} |")
    lines.append(f"| **Recall@5** | **{metrics['recall_at_5']:.2%}** |")
    lines.append(f"| 平均检索耗时 | {metrics['avg_latency']:.2f}s |")
    lines.append("")
    lines.append("### 3.2 分类型指标\n")
    lines.append("| Category | 类型 | 数量 | Accuracy | Recall@1 | Recall@3 | Recall@5 | 平均耗时 |")
    lines.append("|----------|------|------|----------|----------|----------|----------|----------|")
    for cat, info in sorted(metrics["per_category"].items()):
        lines.append(f"| {cat} | {info['label']} | {info['count']} | {info['accuracy']:.2%} | {info['recall_at_1']:.2%} | {info['recall_at_3']:.2%} | {info['recall_at_5']:.2%} | {info['avg_latency']:.2f}s |")
    lines.append("")

    # Per-sample breakdown
    lines.append("### 3.3 分样本指标\n")
    lines.append("| 样本 | QA数 | Accuracy | Recall@1 | Recall@3 | Recall@5 |")
    lines.append("|------|------|----------|----------|----------|----------|")
    for sr in sample_results:
        rs = sr["qa_results"]
        n = len(rs)
        acc = sum(1 for r in rs if r["hit"]) / n if n else 0
        r1 = sum(1 for r in rs if r["recall_at_1"]) / n if n else 0
        r3 = sum(1 for r in rs if r["recall_at_3"]) / n if n else 0
        r5 = sum(1 for r in rs if r["recall_at_5"]) / n if n else 0
        lines.append(f"| {sr['sample_id']} | {n} | {acc:.2%} | {r1:.2%} | {r3:.2%} | {r5:.2%} |")
    lines.append("")

    # Iterations
    if iterations:
        lines.append("## 4. 迭代优化过程\n")
        for i, it in enumerate(iterations):
            lines.append(f"### 第 {i+1} 轮迭代\n")
            lines.append(f"**改动点**：{it['change']}\n")
            lines.append("| 指标 | 改动前 | 改动后 | 变化 |")
            lines.append("|------|--------|--------|------|")
            for m in ["accuracy", "recall_at_1", "recall_at_3", "recall_at_5"]:
                before = it["before"][m]
                after = it["after"][m]
                delta = after - before
                arrow = "↑" if delta > 0 else ("↓" if delta < 0 else "→")
                lines.append(f"| {m} | {before:.2%} | {after:.2%} | {arrow} {abs(delta):.2%} |")
            lines.append(f"\n**分析**：{it['analysis']}\n")
    else:
        lines.append("## 4. 迭代优化过程\n")
        lines.append("(本轮为基线评测，未触发迭代优化；详见第 6 节结论)\n")

    lines.append("## 5. 失败案例分析\n")
    misses = [r for r in [rr for sr in sample_results for rr in sr["qa_results"]] if not r["hit"]]
    if misses:
        lines.append(f"共 {len(misses)} 个 miss 案例，选取典型分析：\n")
        for r in misses[:5]:
            lines.append(f"### Miss: [{r['sample_id']}] cat{r['category']}({r['category_label']})")
            lines.append(f"- **问题**：{r['question']}")
            lines.append(f"- **标准答案**：{r['gold_answer'] or '(空)'}")
            lines.append(f"- **检索到的原子数**：{r['retrieved_count']}")
            if r["retrieved_atoms"]:
                lines.append(f"- **Top 检索结果**：")
                for a in r["retrieved_atoms"][:3]:
                    lines.append(f"  - {a['predicate']} → {a['object_value']}")
            else:
                lines.append(f"- **Top 检索结果**：(空)")
            lines.append(f"- **判定原因**：{r['judge_reason']}")
            lines.append(f"- **合成答案**：{r['synth_answer'][:150]}")
            lines.append("")
    else:
        lines.append("无 miss 案例。\n")

    lines.append("## 6. 结论与建议\n")
    acc = metrics["accuracy"]
    r5 = metrics["recall_at_5"]
    lines.append(f"### 基线达标情况\n")
    lines.append(f"- Accuracy 基线预期 ≥ 0.6，实际 **{acc:.2%}** → {'✅ 达标' if acc >= 0.6 else '❌ 未达标'}")
    lines.append(f"- Recall@5 基线预期 ≥ 0.7，实际 **{r5:.2%}** → {'✅ 达标' if r5 >= 0.7 else '❌ 未达标'}\n")

    lines.append("### 关键发现\n")
    # Auto-generate findings based on metrics
    if r5 < 0.7:
        lines.append("- **检索召回不足**：Recall@5 未达标，主要原因分析：")
        lines.append("  - 当前 embedding 为 hash-based（非语义），vector search 召回随机性大")
        lines.append("  - `search_atoms_by_text` 用 LIKE 全文匹配，对英文长句命中率有限")
        lines.append("  - topic 匹配依赖 LLM 主题抽取质量，跨 session 的主题归并不一定准确")
    if acc < 0.6:
        lines.append("- **答案准确率不足**：Accuracy 未达标，除召回问题外：")
        lines.append("  - LLM synthesis 在检索结果不完整时倾向于回答'未找到'")
        lines.append("  - 多跳推理（cat3）和开放域（cat5）问题对图谱关联能力要求高")
    lines.append("")
    lines.append("### 优化建议\n")
    lines.append("1. **引入语义 embedding**：替换 hash-based embedding 为真实语义模型（如 BGE/m3e），可显著提升 vector search 召回")
    lines.append("2. **增强英文抽取**：当前 EXTRACTION_PROMPT 以中文为主，英文对话的实体/原子抽取可能不够精确，建议增加英文示例")
    lines.append("3. **优化全文检索**：`search_atoms_by_text` 的 LIKE 匹配可升级为 FTS5 全文索引，支持词级匹配")
    lines.append("4. **调整 RRF 参数**：可尝试降低 rrf_k（60→40）让 top 排名权重更高，或增加 entity-linked atom 权重")
    lines.append("5. **多跳推理增强**：对 cat3 问题，增大 beam_width 和 max_hops，强化 CAUSES 边遍历")
    lines.append("6. **开放域处理**：cat5（空答案）问题可特殊处理——当 gold answer 为空时，检索到任何相关记忆即算合理召回\n")

    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"\n报告已写入：{REPORT_PATH}")


async def main():
    print("=" * 70)
    print("Task 2: LoCoMo 评测 — 记忆图谱检索准确率与召回率")
    print("=" * 70)
    print(f"评测数据库: {EVAL_DB_PATH}")
    print(f"LoCoMo 数据: {LOCOMO_DATA}")
    print(f"样本: {SAMPLE_IDS}")

    # Clean slate: remove old eval db
    if os.path.exists(EVAL_DB_PATH):
        os.remove(EVAL_DB_PATH)
        print(f"已删除旧评测库: {EVAL_DB_PATH}")

    # Load data
    data = load_locomo()
    print(f"LoCoMo 数据加载完成：{len(data)} 个样本")

    # Init DB, pipeline, search engine
    db = SQLiteGraphDB(db_path=EVAL_DB_PATH)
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

    # Run eval per sample
    sample_results = []
    for sid in SAMPLE_IDS:
        sample = next((s for s in data if s["sample_id"] == sid), None)
        if not sample:
            print(f"WARNING: sample {sid} not found, skipping")
            continue
        targets = QA_PER_CAT if sid != "conv-30" else QA_PER_CAT_30
        sr = await run_sample(sample, db, pipeline, search_engine, targets)
        sample_results.append(sr)

    # Compute metrics
    all_qa_results = [r for sr in sample_results for r in sr["qa_results"]]
    metrics = compute_metrics(all_qa_results)

    # Save detailed results
    with open(DETAILED_RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump({"metrics": metrics, "sample_results": sample_results}, f,
                  ensure_ascii=False, indent=2)
    print(f"\n详细结果已保存：{DETAILED_RESULTS_PATH}")

    # Print summary
    print("\n" + "=" * 70)
    print("评测汇总")
    print("=" * 70)
    print(f"  总 QA 数: {metrics['total_qa']}")
    print(f"  Accuracy:    {metrics['accuracy']:.2%}")
    print(f"  Recall@1:    {metrics['recall_at_1']:.2%}")
    print(f"  Recall@3:    {metrics['recall_at_3']:.2%}")
    print(f"  Recall@5:    {metrics['recall_at_5']:.2%}")
    print(f"  平均耗时:    {metrics['avg_latency']:.2f}s")
    print("\n  分类型:")
    for cat, info in sorted(metrics["per_category"].items()):
        print(f"    cat{cat}({info['label']}): n={info['count']} acc={info['accuracy']:.2%} r@5={info['recall_at_5']:.2%}")

    # Write report
    write_report(metrics, sample_results, iterations=[])

    db.close()
    print("\nDone.")


if __name__ == "__main__":
    asyncio.run(main())
