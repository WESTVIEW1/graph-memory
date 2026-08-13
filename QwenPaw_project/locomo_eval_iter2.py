# -*- coding: utf-8 -*-
"""Task 2 — Iteration 2: Fix rerank importance + keyword text search + per-sample isolation.

Changes from baseline:
1. Rerank: importance weight damped (1.0+imp → 1.0+imp*0.05) so RRF relevance dominates
2. Text search: split query into keywords, OR-match, join entity names
3. Per-sample user_id isolation: conv-26 and conv-30 use DIFFERENT user_ids to prevent
   cross-sample atom contamination

This is a full re-extraction + re-eval (uses the fixed search_engine.py + sqlite_db.py).
For speed, runs only conv-26 first (15 QAs).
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

import aiohttp
import numpy as np

PROJECT_SRC = r"E:\平安银行\C端投顾\记忆\GraphMemory0808\QwenPaw_project"
sys.path.insert(0, PROJECT_SRC)

from qwenpaw.agents.memory.pcmg_lite.sqlite_db import SQLiteGraphDB
from qwenpaw.agents.memory.pcmg_lite.adjudicator import Adjudicator, AdjudicatorConfig
from qwenpaw.agents.memory.pcmg_lite.pipeline import MemoryPipeline
from qwenpaw.agents.memory.pcmg_lite.search_engine import SearchEngine

EVAL_DB_PATH = os.path.join(PROJECT_SRC, "locomo_eval_iter2.db")
LOCOMO_DATA = os.path.join(PROJECT_SRC, "locomo10.json")
DETAILED_RESULTS_PATH = os.path.join(PROJECT_SRC, "locomo_eval_iter2_results.json")
BASELINE_RESULTS_PATH = os.path.join(PROJECT_SRC, "locomo_eval_results.json")

API_KEY = "sk-5fdd46196b2e4bbab8b2f9a1c2c6b492"
LLM_MODEL = "deepseek-chat"
LLM_BASE_URL = "https://api.deepseek.com/v1/chat/completions"
LLM_SLEEP = 0.6

# Run BOTH samples with per-sample user_ids
SAMPLE_IDS = ["conv-26", "conv-30"]
QA_PER_CAT = {1: 3, 2: 3, 3: 2, 4: 4, 5: 3}
QA_PER_CAT_30 = {1: 3, 2: 4, 4: 5, 5: 3}
RANDOM_SEED = 42

CATEGORY_LABELS = {1: "single_hop", 2: "temporal", 3: "multi_hop", 4: "single_hop_variant", 5: "open_domain"}
AGENT_ID = "locomo_eval_agent"


async def llm_call(prompt: str) -> str:
    if not API_KEY:
        return "{}"
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    payload = {"model": LLM_MODEL, "messages": [{"role": "user", "content": prompt}],
               "temperature": 0.1, "max_tokens": 2048}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(LLM_BASE_URL, headers=headers, json=payload,
                                    timeout=aiohttp.ClientTimeout(total=90)) as resp:
                if resp.status == 429:
                    await asyncio.sleep(3)
                    async with session.post(LLM_BASE_URL, headers=headers, json=payload,
                                            timeout=aiohttp.ClientTimeout(total=90)) as resp2:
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
    vec = np.zeros(DIM)
    for i in range(DIM):
        h = hashlib.sha256(f"{text}:{i}:{DIM}".encode()).digest()
        vec[i] = (int.from_bytes(h[:4], "big") / (2**32)) * 2 - 1
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()


TRANSLATE_PROMPT = """Translate the following English question into Chinese naturally and concisely.
Keep entity names (people, places) as-is but transliterate if needed.
Output ONLY the translated Chinese question, nothing else.

English: {question}

Chinese:"""


async def translate_query(question: str) -> str:
    prompt = TRANSLATE_PROMPT.format(question=question)
    resp = await llm_call(prompt)
    text = resp.strip().strip('"').strip("'").strip()
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    return lines[0] if lines else question


ANSWER_MATCH_PROMPT = """You are an answer-matching judge for a memory retrieval system.

Given:
- A question
- The gold (reference) answer
- The retrieved memory atoms (context) from the memory graph

Decide whether the retrieved context contains information that correctly answers
the question AND is consistent with the gold answer.

Be semantic, not lexical: paraphrases and equivalent facts count as a match.
The retrieved atoms may be in Chinese while the question/answer are in English —
judge by semantic equivalence (e.g., "收养机构" = "adoption agency").
If the gold answer is EMPTY (open-domain question), judge HIT only if the
retrieved context clearly contains a reasonable answer. If empty/irrelevant, MISS.

---
Question: {question}

Gold answer: {gold_answer}

Retrieved context (memory atoms, may be Chinese):
{retrieved_context}
---

Respond with ONLY a JSON object:
{{
  "hit": true/false,
  "reason": "one sentence explanation"
}}"""


async def judge_answer(question: str, gold_answer: str, retrieved_atoms: list) -> dict:
    if not retrieved_atoms:
        return {"hit": False, "reason": "no retrieved atoms"}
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
        ctx_parts.append(f"[{i+1}] subject={subj} | {pred} -> {obj}"
                         + (f" | evidence: {ev}" if ev else ""))
    ctx_str = "\n".join(ctx_parts) if ctx_parts else "(empty)"
    prompt = ANSWER_MATCH_PROMPT.format(
        question=question,
        gold_answer=gold_answer or "(empty — open-domain question)",
        retrieved_context=ctx_str,
    )
    resp = await llm_call(prompt)
    try:
        m = re.search(r'(\{[\s\S]*\})', resp)
        text = m.group(1) if m else resp
        data = json.loads(text)
        return {"hit": bool(data.get("hit", False)), "reason": str(data.get("reason", ""))}
    except Exception:
        return {"hit": False, "reason": f"parse error: {resp[:120]}"}


def load_locomo():
    with open(LOCOMO_DATA, "r", encoding="utf-8") as f:
        return json.load(f)


def evidence_sessions(qa: dict) -> set:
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


def compute_metrics(all_results: list) -> dict:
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


async def run_sample(sample, db, pipeline, search_engine, targets, user_id):
    sid = sample["sample_id"]
    conv = sample["conversation"]
    print(f"\n{'='*70}\nSample: {sid} (user_id={user_id})\n{'='*70}")

    qa_subset = select_qa_subset(sample, targets)
    needed_sessions = set()
    for q in qa_subset:
        needed_sessions.update(evidence_sessions(q))
    needed_sessions.add(1)
    session_nums = sorted(needed_sessions)
    print(f"Selected {len(qa_subset)} QAs across {len(session_nums)} sessions: {session_nums}")

    # Inject sessions
    all_episode_ids = []
    t0 = time.time()
    for sn in session_nums:
        sk = f"session_{sn}"
        if sk not in conv:
            continue
        tk = f"session_{sn}_date_time"
        ts = conv.get(tk, "")
        msgs = []
        for turn in conv[sk]:
            speaker = turn.get("speaker", "?")
            text = turn.get("text", "")
            role = "user" if speaker == conv["speaker_a"] else "assistant"
            content = f"[{speaker}]: {text}"
            msg = {"role": role, "content": content}
            if ts:
                msg["timestamp"] = ts
            msgs.append(msg)
        if not msgs:
            continue
        ep_ids = await pipeline.fast_path(messages=msgs, user_id=user_id, agent_id=AGENT_ID,
                                          session_id=f"{sid}_s{sn}")
        all_episode_ids.extend(ep_ids)
    all_episode_ids.extend(await pipeline.flush_remaining(user_id, AGENT_ID, f"{sid}_s{session_nums[-1]}"))
    print(f"Phase 1 (fast_path): {len(all_episode_ids)} episodes ({time.time()-t0:.0f}s)")

    t0 = time.time()
    total_atoms = {"added": 0, "updated": 0, "deleted": 0, "noop": 0}
    for i, eid in enumerate(all_episode_ids):
        r = await pipeline.slow_path(episode_id=eid, user_id=user_id, agent_id=AGENT_ID)
        for k in total_atoms:
            total_atoms[k] += r["atoms"].get(k, 0)
        if (i+1) % 5 == 0:
            print(f"  slow_path [{i+1}/{len(all_episode_ids)}] cumul: {total_atoms}")
    print(f"Phase 2 (slow_path): {total_atoms} ({time.time()-t0:.0f}s)")

    c = db._conn.execute("SELECT COUNT(*) FROM memory_atom WHERE user_id=? AND status='active'", (user_id,))
    print(f"DB: {c.fetchone()[0]} active atoms for {user_id}")

    # QA eval with translation + fixed search
    results = []
    for i, qa in enumerate(qa_subset):
        question = qa["question"]
        gold = qa.get("answer", "")
        cat = qa["category"]
        print(f"\n  QA [{i+1}/{len(qa_subset)}] cat{cat}: {question[:65]}")

        zh_query = await translate_query(question)
        print(f"       zh: {zh_query[:55]}")

        t0 = time.time()
        search_result = await search_engine.search(query=zh_query, user_id=user_id, agent_id=AGENT_ID)
        latency = time.time() - t0

        atoms = search_result.get("results", [])
        answer = search_result.get("answer", "")
        print(f"       lat={latency:.2f}s atoms={len(atoms)}")
        if atoms:
            top = atoms[0]
            print(f"       top1: {str(top.get('predicate',''))[:42]} -> {str(top.get('object_value','') or top.get('object_id',''))[:35]} (sc={top.get('_final_score',0):.3f})")

        judgement = await judge_answer(question, gold, atoms)
        hit = judgement["hit"]
        recall_at = {}
        for k in [1, 3, 5]:
            topk = atoms[:k]
            recall_at[k] = (await judge_answer(question, gold, topk))["hit"] if topk else False

        result = {
            "sample_id": sid, "category": cat,
            "category_label": CATEGORY_LABELS.get(cat, "?"),
            "question": question, "zh_query": zh_query,
            "gold_answer": gold, "evidence": qa.get("evidence", []),
            "retrieved_count": len(atoms),
            "retrieved_atoms": [
                {"predicate": a.get("predicate", ""),
                 "object_value": a.get("object_value", "") or a.get("object_id", ""),
                 "_final_score": a.get("_final_score", 0)}
                for a in atoms[:5]
            ],
            "synth_answer": answer[:300],
            "hit": hit,
            "recall_at_1": recall_at[1], "recall_at_3": recall_at[3], "recall_at_5": recall_at[5],
            "latency": latency, "judge_reason": judgement["reason"],
        }
        results.append(result)
        print(f"       HIT={hit} R@1={recall_at[1]} R@3={recall_at[3]} R@5={recall_at[5]} | {judgement['reason'][:50]}")

    return results


async def main():
    print("=" * 70)
    print("Task 2 — Iteration 2: Rerank fix + keyword text search + per-sample isolation")
    print("=" * 70)

    if os.path.exists(EVAL_DB_PATH):
        os.remove(EVAL_DB_PATH)
        print(f"Removed old {EVAL_DB_PATH}")

    data = load_locomo()
    db = SQLiteGraphDB(db_path=EVAL_DB_PATH)
    db.connect()

    adj = Adjudicator(AdjudicatorConfig(exact_hash_match=True, min_confidence_add=0.3, candidate_top_k=5))
    pipeline = MemoryPipeline(db=db, adjudicator=adj, embed_fn=embed_fn, llm_call=llm_call,
                              fast_path_batch_size=5, boundary_max_messages=20)
    search_engine = SearchEngine(db=db, embed_fn=embed_fn, llm_call=llm_call,
                                 beam_width=5, max_hops=2, top_k=10)

    all_qa_results = []
    for sid in SAMPLE_IDS:
        sample = next((s for s in data if s["sample_id"] == sid), None)
        if not sample:
            continue
        targets = QA_PER_CAT if sid != "conv-30" else QA_PER_CAT_30
        user_id = f"locomo_eval_{sid}"  # per-sample isolation!
        rs = await run_sample(sample, db, pipeline, search_engine, targets, user_id)
        all_qa_results.extend(rs)

    metrics = compute_metrics(all_qa_results)
    with open(DETAILED_RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump({"metrics": metrics, "qa_results": all_qa_results}, f, ensure_ascii=False, indent=2)

    with open(BASELINE_RESULTS_PATH, "r", encoding="utf-8") as f:
        baseline = json.load(f)
    bm = baseline["metrics"]

    print("\n" + "=" * 70)
    print("Iteration 2 汇总")
    print("=" * 70)
    print(f"  总 QA 数: {metrics['total_qa']}")
    print(f"  Accuracy:    {metrics['accuracy']:.2%}  (baseline: {bm['accuracy']:.2%})")
    print(f"  Recall@1:    {metrics['recall_at_1']:.2%}  (baseline: {bm['recall_at_1']:.2%})")
    print(f"  Recall@3:    {metrics['recall_at_3']:.2%}  (baseline: {bm['recall_at_3']:.2%})")
    print(f"  Recall@5:    {metrics['recall_at_5']:.2%}  (baseline: {bm['recall_at_5']:.2%})")
    print(f"  平均耗时:    {metrics['avg_latency']:.2f}s  (baseline: {bm['avg_latency']:.2f}s)")
    print("\n  分类型:")
    for cat, info in sorted(metrics["per_category"].items()):
        bi = bm["per_category"].get(cat, {})
        print(f"    cat{cat}({info['label']}): n={info['count']} acc={info['accuracy']:.2%}(b {bi.get('accuracy',0):.2%}) r@5={info['recall_at_5']:.2%}(b {bi.get('recall_at_5',0):.2%})")

    db.close()
    print(f"\n详细结果: {DETAILED_RESULTS_PATH}")


if __name__ == "__main__":
    asyncio.run(main())
