# -*- coding: utf-8 -*-
"""Topic-first memory search engine.

Retrieval strategy (refined from KAG/MAGMA):
  1. Intent routing (LLM) → query type + extracted entities/topics
  2. Topic matching → find relevant topics from user query
  3. Entity expansion → under matched topics, find related entities
  4. RRF anchor retrieval → full-text + vector for MemoryAtoms
  5. Beam search → multi-hop expansion along edges
  6. Path decay rerank → score penalties for longer paths
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .prompts import INTENT_ROUTER_PROMPT, SYNTHESIS_PROMPT

logger = logging.getLogger(__name__)


async def _maybe_await(call_result: Any) -> Any:
    """Await if coroutine, return directly otherwise."""
    if asyncio.iscoroutine(call_result):
        return await call_result
    return call_result


# =========================================================================
# Search engine
# =========================================================================


class SearchEngine:
    """Multi-stage memory retrieval with topic-first routing."""

    # ------------------------------------------------------------------
    # Keywords for quick intent classification (bypass LLM for simple queries)
    # ------------------------------------------------------------------
    _WHY_KEYWORDS = (
        "为什么", "为何", "原因", "导致", "造成", "引起", "怎么造成的",
        "什么原因", "怎么会", "why", "cause", "reason",
    )
    _WHEN_KEYWORDS = (
        "何时", "什么时候", "多久", "时间", "哪一年", "哪天",
        "几月", "几号", "几点", "先后", "顺序", "之前", "之后",
        "when", "how long", "before", "after",
    )
    _GLOBAL_KEYWORDS = (
        "哪些", "所有", "全部", "列出", "分别", "都",
        "有哪些", "有什么", "列举", "总结", "汇总",
        "all", "list", "every", "summarize",
    )
    _ENTITY_KEYWORDS = (
        "什么是", "是什么", "介绍一下", "介绍一下",
        "who is", "what is", "tell me about",
    )
    # Simple FACT queries bypass LLM intent if they match these patterns
    _FACT_PATTERNS = (
        # Pattern: entity + property question (Chinese)
        r"(.+)的(.+)是[什么多少]",
        r"(.+)喜欢什么",
        r"(.+)的偏好",
        r"(.+)的?风险偏好",
        r"(.+)收益率",
        r"(.+)持仓",
        r"(.+)买了什么",
        r"(.+)投资了",
        # Pattern: direct attribute lookup
        r"(.+)有没有",
        r"(.+)是否",
    )

    def __init__(
        self,
        db: Any,  # GraphDB or SqliteGraphDB
        embed_fn: Optional[Callable] = None,
        llm_call: Optional[Callable] = None,
        beam_width: int = 5,
        max_hops: int = 2,
        top_k: int = 10,
        rrf_k: int = 60,
        use_quick_intent: bool = True,   # NEW: bypass LLM for simple queries
    ):
        self.db = db
        self.embed_fn = embed_fn
        self.llm_call = llm_call
        self.beam_width = beam_width
        self.max_hops = max_hops
        self.top_k = top_k
        self.rrf_k = rrf_k
        self._decay_rate = 0.85  # per-hop multiplier
        self.use_quick_intent = use_quick_intent

    # ------------------------------------------------------------------
    # Main entry
    # ------------------------------------------------------------------

    async def search(
        self,
        query: str,
        user_id: str,
        agent_id: str,
        context: Optional[dict] = None,
    ) -> dict:
        """Full search pipeline: intent → topic → entities → atoms → beam → [causal] → synthesis."""
        # Stage 1: Intent routing (keyword-first, LLM for complex)
        intent = await self._route_intent(query)

        # Stage 2: Topic matching ← topic-first
        matched_topics = await self._match_topics(
            query, intent, user_id, agent_id
        )

        # Stage 3: Entity expansion under matched topics
        candidate_entity_ids: Set[str] = set()
        for topic in matched_topics:
            topic_entities = await _maybe_await(self.db.get_topic_entities(topic["id"]))
            for e in topic_entities:
                candidate_entity_ids.add(e["id"])

        # Stage 4: RRF anchor retrieval
        anchors = await self._rrf_retrieve(
            query, user_id, agent_id,
            topic_ids=[t["id"] for t in matched_topics],
            entity_ids=list(candidate_entity_ids),
        )

        if not anchors:
            logger.info("Search: no anchors found, returning empty")
            return {
                "results": [],
                "answer": "未找到相关记忆。",
                "intent": intent,
                "matched_topics": matched_topics,
                "beam_traces": [],
            }

        # Stage 5: Beam search expansion
        beam_traces = await self._beam_search(
            anchors, intent, user_id, agent_id
        )

        # Stage 5.5: CAUSES-aware traversal for WHY/WHEN intents
        if intent["intent"] in ("WHY", "WHEN"):
            causal_results = await self._expand_causal_chain(
                beam_traces, intent, user_id, agent_id
            )
            # Merge: causal results appended with causal_score
            causal_ids = {r["id"] for r in causal_results}
            for existing in beam_traces:
                if existing["id"] not in causal_ids:
                    existing["_causal_score"] = 0
            beam_traces.extend(causal_results)

        # Stage 6: Path decay rerank
        ranked = self._path_decay_rerank(beam_traces)

        # Stage 6.5: WHEN intent — boost atoms with time_value
        if intent["intent"] == "WHEN":
            ranked.sort(
                key=lambda x: (
                    -(1.0 if x.get("time_value") else 0.0),  # 有时间的优先
                    -float(x.get("_final_score", 0.0)),       # 再按分数
                )
            )

        top_results = ranked[: self.top_k]

        # Stage 7: Synthesis
        # Optimization: simple FACT queries skip LLM synthesis (use template)
        answer = ""
        if self.llm_call and top_results:
            if intent["intent"] == "FACT" and intent.get("confidence", 0) >= 0.7:
                # Simple FACT: use fast template, skip LLM
                answer = self._template_answer(query, top_results)
            else:
                answer = await self._synthesize(query, top_results, intent)
        elif top_results:
            answer = self._template_answer(query, top_results)

        return {
            "results": top_results,
            "answer": answer,
            "intent": intent,
            "matched_topics": [
                {"id": t["id"], "name": t.get("name", ""), "summary": t.get("summary", "")}
                for t in matched_topics
            ],
            "beam_traces": beam_traces[:20],
        }

    # ------------------------------------------------------------------
    # Stage 1: Intent routing
    # ------------------------------------------------------------------

    async def _route_intent(self, query: str) -> dict:
        """Intent routing with quick keyword-first strategy.

        Optimization: Simple queries bypass LLM entirely. Only complex queries
        (WHY, GLOBAL with multi-constraint, ambiguous) use LLM routing.
        """
        # Step 1: Always try keyword classification first
        kw_intent = _keyword_intent(query)

        # Step 2: If keyword confidence high AND intent is simple (FACT/ENTITY/WHEN),
        #          skip LLM call entirely
        can_skip_llm = (
            self.use_quick_intent
            and kw_intent["confidence"] >= 0.7
            and kw_intent["intent"] in ("FACT", "ENTITY", "WHEN")
        )
        if can_skip_llm:
            logger.debug(f"Quick intent: {kw_intent['intent']} (keyword, conf={kw_intent['confidence']:.2f})")
            return kw_intent

        # Step 3: Fall back to LLM for complex queries
        if not self.llm_call:
            return kw_intent

        prompt = INTENT_ROUTER_PROMPT.format(query=query)
        try:
            resp = await self.llm_call(prompt)
            data = json.loads(resp) if isinstance(resp, str) else resp
            return {
                "intent": data.get("intent", "FACT"),
                "confidence": float(data.get("confidence", 0.5)),
                "entities": data.get("extracted_entities", []),
                "topics": data.get("extracted_topics", []),
                "time_window": data.get("time_window", {}),
                "keywords": data.get("keywords", kw_intent["keywords"]),
            }
        except Exception as e:
            logger.warning(f"Intent routing failed, using keyword fallback: {e}")
            return kw_intent

    # ------------------------------------------------------------------
    # Stage 2: Topic matching (topic-first)
    # ------------------------------------------------------------------

    async def _match_topics(
        self,
        query: str,
        intent: dict,
        user_id: str,
        agent_id: str,
    ) -> List[dict]:
        """Match relevant topics before retrieving entities.

        Strategy:
          1. Vector search on topic centroid_vec (if embed_fn available)
          2. Text match on topic name/summary using intent keywords
          3. Merge and rank
        """
        matched: List[Tuple[dict, float]] = []
        seen: Set[str] = set()

        # Vector search
        if self.embed_fn:
            try:
                q_emb = await self._embed(query)
                if q_emb:
                    vectors = await _maybe_await(self.db.search_topics_by_vector(
                        q_emb, user_id, agent_id, top_k=5
                    ))
                    for topic in vectors:
                        if topic["id"] not in seen:
                            matched.append((topic, 0.8))
                            seen.add(topic["id"])
            except Exception as e:
                logger.warning(f"Topic vector search error: {e}")

        # Text match using intent keywords
        keywords = intent.get("keywords", [query])
        intent_topics = intent.get("topics", [])
        all_terms = set(keywords + intent_topics)

        if all_terms and not matched:
            # Fallback: text-based topic lookup
            for term in all_terms:
                try:
                    text_matches = await _maybe_await(self.db.search_topics_by_text(
                        term, user_id, agent_id
                    ))
                    for topic in text_matches:
                        if topic["id"] not in seen:
                            matched.append((topic, 0.6))
                            seen.add(topic["id"])
                except Exception:
                    pass

        # Sort by score desc
        matched.sort(key=lambda x: x[1], reverse=True)
        return [m[0] for m in matched[:3]]

    # ------------------------------------------------------------------
    # Stage 3: Entity expansion is done inline in search()
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Stage 4: RRF anchor retrieval
    # ------------------------------------------------------------------

    async def _rrf_retrieve(
        self,
        query: str,
        user_id: str,
        agent_id: str,
        topic_ids: List[str] = None,
        entity_ids: List[str] = None,
    ) -> List[dict]:
        """Reciprocal Rank Fusion: merge vector + text + entity-lookup results.

        Iteration-3 fix: rebalanced source weights. Text match is the strongest
        query-relevance signal (boosted to 3.0). Topic/entity lookups are recall
        expanders, not relevance signals (reduced to 0.5). Previously topic/entity
        had 1.5 weight, letting high-frequency topic members dominate regardless
        of query relevance.
        """
        scored: Dict[str, float] = {}

        # Source 1: Vector search on atoms (weight 1.0)
        if self.embed_fn:
            try:
                q_emb = await self._embed(query)
                if q_emb:
                    vec_atoms = await _maybe_await(self.db.search_similar_atoms(
                        q_emb, user_id, agent_id, top_k=20
                    ))
                    for rank, atom in enumerate(vec_atoms):
                        scored[atom["id"]] = scored.get(atom["id"], 0) + 1.0 / (
                            self.rrf_k + rank + 1
                        )
            except Exception as e:
                logger.warning(f"Vector search error: {e}")

        # Source 2: Full-text match on predicate + object_value (weight 3.0 — primary relevance)
        try:
            text_atoms = await _maybe_await(self.db.search_atoms_by_text(
                query, user_id, agent_id, limit=20
            ))
            for rank, atom in enumerate(text_atoms):
                scored[atom["id"]] = scored.get(atom["id"], 0) + 3.0 / (
                    self.rrf_k + rank + 1
                )
        except Exception as e:
            logger.warning(f"Text search error: {e}")

        # Source 3: Atoms linked to matched entities (weight 0.5 — recall expander)
        if entity_ids:
            try:
                entity_atoms = await _maybe_await(self.db.get_entity_atoms(
                    entity_ids[:10], user_id, agent_id
                ))
                for rank, atom in enumerate(entity_atoms):
                    scored[atom["id"]] = scored.get(atom["id"], 0) + 0.5 / (
                        self.rrf_k + rank + 1
                    )
            except Exception as e:
                logger.warning(f"Entity atom lookup error: {e}")

        # Source 4: Atoms in matched topics (weight 0.5 — recall expander)
        if topic_ids:
            try:
                topic_atoms = await _maybe_await(self.db.get_topic_atoms(
                    topic_ids, user_id, agent_id
                ))
                for rank, atom in enumerate(topic_atoms):
                    scored[atom["id"]] = scored.get(atom["id"], 0) + 0.5 / (
                        self.rrf_k + rank + 1
                    )
            except Exception as e:
                logger.warning(f"Topic atom lookup error: {e}")

        # Resolve atoms from IDs
        if not scored:
            return []

        top_ids = sorted(scored, key=scored.get, reverse=True)[:30]
        resolved = []
        for aid in top_ids:
            try:
                atom = await _maybe_await(self.db.get_atom(aid))
                if atom:
                    atom["_rrf_score"] = scored[aid]
                    resolved.append(atom)
            except Exception:
                pass

        return resolved

    # ------------------------------------------------------------------
    # Stage 5: Beam search
    # ------------------------------------------------------------------

    async def _beam_search(
        self,
        anchors: List[dict],
        intent: dict,
        user_id: str,
        agent_id: str,
    ) -> List[dict]:
        """Adaptive beam search with configurable width and hops."""
        beams: List[dict] = []
        visited: Set[str] = set()

        # Seed with anchors
        for anchor in anchors[: self.beam_width * 2]:
            beams.append({
                "path": [anchor],
                "score": anchor.get("_rrf_score", 0.5),
                "hops": 0,
            })
            visited.add(anchor["id"])

        # Expand
        for hop in range(1, self.max_hops + 1):
            new_beams: List[dict] = []

            for beam in beams:
                if beam["hops"] >= hop:
                    new_beams.append(beam)
                    continue

                current = beam["path"][-1]
                neighbors = await self._expand_neighbors(
                    current, user_id, agent_id
                )

                added = 0
                for nb, weight in neighbors:
                    if nb["id"] in visited:
                        continue
                    visited.add(nb["id"])
                    decay = self._decay_rate ** hop
                    new_beams.append({
                        "path": beam["path"] + [nb],
                        "score": beam["score"] * decay * weight,
                        "hops": hop,
                    })
                    added += 1
                    if added >= self.beam_width:
                        break

                if added == 0:
                    new_beams.append(beam)

            beams = sorted(new_beams, key=lambda b: b["score"], reverse=True)
            beams = beams[: self.beam_width * 2]

        # Flatten results
        seen: Set[str] = set()
        results = []
        for beam in sorted(beams, key=lambda b: b["score"], reverse=True):
            for node in beam["path"]:
                if node["id"] not in seen:
                    node["_beam_score"] = beam["score"]
                    node["_hops"] = beam["hops"]
                    results.append(node)
                    seen.add(node["id"])

        return results

    async def _expand_neighbors(
        self, atom: dict, user_id: str, agent_id: str
    ) -> List[Tuple[dict, float]]:
        """Expand from an atom along edges."""
        neighbors = []
        try:
            edges = await _maybe_await(self.db.get_atom_edges(atom["id"]))
            for edge in edges:
                tgt_id = edge.get("tgt_id") or edge.get("src_id")
                if tgt_id and tgt_id != atom["id"]:
                    tgt = await _maybe_await(self.db.get_atom(tgt_id))
                    if tgt:
                        w = float(edge.get("weight", 0.5))
                        neighbors.append((tgt, w))
        except Exception:
            pass
        return neighbors

    # ------------------------------------------------------------------
    # Stage 6: Path decay rerank
    # ------------------------------------------------------------------

    def _path_decay_rerank(self, results: List[dict]) -> List[dict]:
        """Apply hop-based decay penalty, with causal boost.

        Iteration-2 fix: importance is damped (0.05 multiplier) so that
        RRF relevance score dominates ranking. Previously (1.0 + importance)
        let high-importance atoms dominate regardless of query relevance.
        """
        for r in results:
            hops = r.get("_hops", 0)
            base = r.get("_beam_score", r.get("_rrf_score", 0.5))
            decay = self._decay_rate ** hops
            importance = float(r.get("importance", 0.5))
            confidence = float(r.get("confidence", 0.5))
            # CAUSES-aware boost: atoms from causal chains get bonus
            causal_boost = float(r.get("_causal_score", 0))
            # importance damped: acts as tiebreaker, not primary signal
            r["_final_score"] = (
                base * decay * (1.0 + importance * 0.05) * confidence
                + causal_boost * 0.3  # causal bonus capped at 30% of max
            )
        return sorted(results, key=lambda r: r.get("_final_score", 0), reverse=True)

    # ------------------------------------------------------------------
    # Stage 7: Synthesis
    # ------------------------------------------------------------------

    async def _synthesize(
        self,
        query: str,
        results: List[dict],
        intent: dict,
    ) -> str:
        """LLM synthesizes an answer from retrieved atoms."""
        context_parts = []
        for i, r in enumerate(results[:10]):
            pred = r.get("predicate", "")
            obj = r.get("object_value", "") or r.get("object_id", "")
            ep = r.get("episode_id", "")[:12]
            context_parts.append(f"[{i+1}] {pred} → {obj} (ep:{ep}, c:{r.get('confidence','?'):.2f})")

        prompt = SYNTHESIS_PROMPT.format(
            context="\n".join(context_parts),
            query=query,
        )
        try:
            resp = await self.llm_call(prompt)
            text = resp if isinstance(resp, str) else str(resp)
            # Extract JSON even if there's extra text after it
            m = re.search(r'(\{[\s\S]*\})', text)
            if m:
                text = m.group(1)
            data = json.loads(text)
            return data.get("answer", "") or str(data)
        except Exception as e:
            logger.warning(f"Synthesis failed: {e}")
            # Simple concatenation fallback
            lines = [f"- {r.get('predicate','')} → {r.get('object_value','')}"
                     for r in results[:5]]
            return "检索到的记忆：\n" + "\n".join(lines)

    # ------------------------------------------------------------------
    # Stage 5.5: CAUSES-aware traversal (WHY/WHEN intents)
    # ------------------------------------------------------------------

    async def _expand_causal_chain(
        self,
        beam_traces: List[dict],
        intent: dict,
        user_id: str,
        agent_id: str,
    ) -> List[dict]:
        """Follow CAUSES edges from episodes touched by beam search results.

        For WHY intent: retrieve atoms from upstream (cause) episodes.
        For WHEN intent: retrieve atoms from temporally adjacent episodes.

        This is the key integration point where CAUSES edges finally
        participate in retrieval, fulfilling their architectural role.

        Returns a list of atoms with _causal_score set.
        """
        # Collect unique episode IDs from beam results
        ep_ids: Set[str] = set()
        for trace in beam_traces:
            ep_id = trace.get("episode_id", "")
            if ep_id:
                ep_ids.add(ep_id)

        if not ep_ids:
            return []

        causal_atoms: dict = {}  # atom_id -> {atom_data, _causal_score}

        try:
            # Query CAUSES + PRECEDES edges for these episodes
            for ep_id in list(ep_ids)[:5]:  # limit to 5 episodes to avoid explosion
                edges = await _maybe_await(self.db.get_episode_edges(ep_id))
                for edge in edges:
                    rel_type = edge.get("rel_type", "")
                    tgt_ep_id = edge.get("tgt_id") or edge.get("src_id")

                    if not tgt_ep_id or tgt_ep_id == ep_id:
                        continue

                    is_causal = rel_type == "CAUSES"
                    is_temporal = rel_type == "PRECEDES"

                    if not is_causal and not is_temporal:
                        continue

                    # Get atoms from the causally/temporally linked episode
                    linked_atoms = await _maybe_await(
                        self.db.get_episode_atoms(tgt_ep_id, user_id, agent_id)
                    )

                    # Score: CAUSES edges get higher weight than PRECEDES
                    base_weight = 0.8 if is_causal else 0.4
                    edge_weight = float(edge.get("weight", 0.5))
                    causal_boost = base_weight * edge_weight

                    for atom in linked_atoms:
                        aid = atom["id"]
                        if aid in causal_atoms:
                            # Max score if same atom appears via multiple paths
                            causal_atoms[aid]["_causal_score"] = max(
                                causal_atoms[aid]["_causal_score"], causal_boost
                            )
                        else:
                            atom["_causal_score"] = causal_boost
                            atom["_causal_hops"] = atom.get("_hops", 0) + 1
                            causal_atoms[aid] = atom

        except Exception as e:
            logger.warning(f"Causal expansion error: {e}")

        return list(causal_atoms.values())

    # ------------------------------------------------------------------
    # Stage 7 alternative: Template answer (skip LLM for simple FACT)
    # ------------------------------------------------------------------

    def _template_answer(self, query: str, results: List[dict]) -> str:
        """Generate answer from top results without LLM call.
        Used for simple FACT queries to reduce latency.
        """
        if not results:
            return "未找到相关记忆。"

        lines = []
        for i, r in enumerate(results[:5]):
            pred = str(r.get("predicate", ""))
            obj = str(r.get("object_value", "") or r.get("object_id", ""))
            conf = float(r.get("confidence", 0))
            ep = str(r.get("episode_id", ""))[:8]
            evidence = str(r.get("evidence_span", ""))[:80]

            if pred and obj:
                line = f"[{i+1}] {pred} → {obj}"
            elif pred:
                line = f"[{i+1}] {pred}"
            else:
                continue

            detail = f" (置信度{conf:.0%}"
            if evidence:
                detail += f", 来源: \"{evidence}\""
            detail += ")"
            lines.append(line + detail)

        header = f"关于「{query}」，找到以下记忆：\n"
        return header + "\n".join(lines)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _embed(self, text: str) -> Optional[List[float]]:
        if not self.embed_fn:
            return None
        try:
            result = self.embed_fn(text)
            if asyncio.iscoroutine(result):
                result = await result
            return result
        except Exception:
            return None


# =========================================================================
# Keyword-based intent fallback
# =========================================================================


def _keyword_intent(query: str) -> dict:
    """Comprehensive keyword-based intent classification.

    Returns intent, confidence, entities, topics, time_window, and keywords.
    Designed as the primary routing path for simple queries to avoid LLM latency.
    """
    import re

    q = query.lower()

    # ------------------------------------------------------------------
    # Intent classification with confidence scoring
    # ------------------------------------------------------------------
    why_count = sum(1 for w in SearchEngine._WHY_KEYWORDS if w in q)
    when_count = sum(1 for w in SearchEngine._WHEN_KEYWORDS if w in q)
    global_count = sum(1 for w in SearchEngine._GLOBAL_KEYWORDS if w in q)
    entity_count = sum(1 for w in SearchEngine._ENTITY_KEYWORDS if w in q)

    counts = [
        ("WHY", why_count),
        ("WHEN", when_count),
        ("GLOBAL", global_count),
        ("ENTITY", entity_count),
    ]
    best_intent, best_count = max(counts, key=lambda x: x[1])

    if best_count >= 2:
        intent = best_intent
        confidence = min(0.95, 0.6 + best_count * 0.1)
    elif best_count == 1:
        intent = best_intent
        confidence = 0.6
    else:
        # Check FACT patterns
        is_fact = False
        for pat in SearchEngine._FACT_PATTERNS:
            if re.search(pat, query):
                is_fact = True
                break
        if is_fact:
            intent = "FACT"
            confidence = 0.75
        else:
            intent = "FACT"
            confidence = 0.5  # ambiguous, LLM should take over

    # ------------------------------------------------------------------
    # Entity extraction: Chinese names, org names, product codes
    # ------------------------------------------------------------------
    entities = []
    # Chinese person names (2-3 chars surname pattern)
    cn_names = re.findall(r'(?:王|李|张|刘|陈|杨|赵|黄|周|吴|徐|孙|胡|朱|高|林|何|郭|马|罗|梁|宋|郑|谢|韩|唐|冯|于|董|萧|程|曹|袁|邓|许|傅|沈|曾|彭|吕|苏|卢|蒋|蔡|贾|丁|魏|薛|叶|阎|余|潘|杜|戴|夏|钟|汪|田|任|姜|范|方|石|姚|谭|廖|邹|熊|金|陆|郝|孔|白|崔|康|毛|邱|秦|江|史|顾|侯|邵|孟|龙|万|段|雷|钱|汤|尹|易|常|武|乔|贺|赖|龚|文)(?:[A-Za-z0-9\u4e00-\u9fff]{1,2})', query)
    entities.extend(cn_names)

    # Organization patterns
    org_patterns = re.findall(r'([\u4e00-\u9fff]{2,6}(?:银行|基金|证券|保险|公司|集团|平台|部门|分行|支行))', query)
    entities.extend(org_patterns)

    # Product/fund codes
    product_codes = re.findall(r'([A-Z]{2}\d{6,8}|\d{6}\.[A-Z]{2})', query)
    entities.extend(product_codes)

    # Topics from query
    topics: list = []
    topic_keywords = re.findall(
        r'(投资|理财|基金|股票|债券|保险|养老|教育|购房|医疗|健康|旅行|税务|贷款|信用|资产|收入|支出|预算)',
        query,
    )
    topics = list(set(topic_keywords))

    # ------------------------------------------------------------------
    # Time window extraction
    # ------------------------------------------------------------------
    time_window: dict = {}
    year_match = re.search(r'(\d{4})年', query)
    if year_match:
        time_window["start"] = f"{year_match.group(1)}-01-01T00:00:00"
        time_window["end"] = f"{year_match.group(1)}-12-31T23:59:59"

    # Month range
    month_range = re.search(r'(\d{1,2})月[到至-](\d{1,2})月', query)
    if month_range:
        time_window["month_start"] = int(month_range.group(1))
        time_window["month_end"] = int(month_range.group(2))

    # Relative time: "最近", "过去X天/周/月"
    recent_match = re.search(r'(?:最近|过去|近)(\d+)?\s*(天|周|月|年)', query)
    if recent_match:
        num = int(recent_match.group(1)) if recent_match.group(1) else 1
        unit = recent_match.group(2)
        time_window["relative"] = f"{num}{unit}"
        time_window["is_recent"] = True

    # ------------------------------------------------------------------
    # Keyword extraction (richer than simple regex)
    # ------------------------------------------------------------------
    # Stop words to filter out
    stop_words = {
        "的", "了", "是", "我", "你", "他", "她", "它", "们", "这", "那",
        "什么", "怎么", "如何", "哪些", "哪个", "为什么", "是否", "有没有",
        "吗", "呢", "吧", "啊", "哦", "嗯", "在", "有", "和", "与", "或",
        "一个", "一下", "一些", "这个", "那个", "可以", "需要", "应该",
    }

    # Extract meaningful keywords (2+ char words, filter stop words)
    words = re.findall(r'[\u4e00-\u9fff]{2,}', query)
    keywords = [w for w in words if w not in stop_words]

    # Add entities as keywords too
    for ent in entities:
        if ent not in keywords:
            keywords.insert(0, ent)

    # Deduplicate while preserving order
    seen_kw = set()
    final_keywords = []
    for kw in keywords:
        if kw not in seen_kw:
            final_keywords.append(kw)
            seen_kw.add(kw)

    return {
        "intent": intent,
        "confidence": round(confidence, 2),
        "entities": list(set(entities)),
        "topics": topics,
        "time_window": time_window,
        "keywords": final_keywords[:10] if final_keywords else [query],
    }