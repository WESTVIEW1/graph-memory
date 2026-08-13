# -*- coding: utf-8 -*-
"""Two-path memory construction pipeline.

Fast path: Evidence → Episode (boundary detection + batch storage)
Slow path: Episode → Entity + MemoryAtom → Adjudicate → Persist → Link Topics
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .prompts import (
    EXTRACTION_PROMPT,
    EPISODE_BOUNDARY_PROMPT,
    TOPIC_ASSIGNMENT_PROMPT,
    CAUSAL_DETECTION_PROMPT,
)
from .adjudicator import Adjudicator

logger = logging.getLogger(__name__)


async def _maybe_await(call_result: Any) -> Any:
    """Await if coroutine, return directly otherwise."""
    if asyncio.iscoroutine(call_result):
        return await call_result
    return call_result


class MemoryPipeline:
    """Orchestrates evidence → episode → atoms → edges."""

    def __init__(
        self,
        db: Any,
        adjudicator: Adjudicator,
        embed_fn: Optional[Callable] = None,
        llm_call: Optional[Callable] = None,
        fast_path_batch_size: int = 5,
        boundary_timeout_minutes: int = 30,
        boundary_max_messages: int = 20,
    ):
        self.db = db
        self.adjudicator = adjudicator
        self.embed_fn = embed_fn
        self.llm_call = llm_call
        self.fast_path_batch_size = fast_path_batch_size
        self.boundary_timeout_minutes = boundary_timeout_minutes
        self.boundary_max_messages = boundary_max_messages

        # Episode buffer: { (user_id, agent_id, session_id): [messages] }
        self._episode_buffer: Dict[Tuple[str, str, str], List[dict]] = {}

    # =================================================================
    # Fast path: evidence → episode (with boundary detection)
    # =================================================================

    async def fast_path(
        self,
        messages: List[dict],
        user_id: str,
        agent_id: str,
        session_id: str = "",
    ) -> List[str]:
        """Accumulate messages, detect episode boundaries, persist episodes.

        Returns list of created episode IDs.
        """
        buffer_key = (user_id, agent_id, session_id or "default")
        if buffer_key not in self._episode_buffer:
            self._episode_buffer[buffer_key] = []

        created_ids: List[str] = []
        buffer = self._episode_buffer[buffer_key]

        for msg in messages:
            buffer.append(msg)

            # Check: should we end current episode?
            should_flush = False
            flush_reason = ""

            # Force flush on max messages
            if len(buffer) >= self.boundary_max_messages:
                should_flush = True
                flush_reason = "max_messages"

            # Force flush on time gap (if timestamps available)
            elif len(buffer) >= 2:
                t1 = buffer[-2].get("timestamp")
                t2 = buffer[-1].get("timestamp")
                if t1 and t2:
                    try:
                        from dateutil.parser import parse as dt_parse
                        dt1 = dt_parse(t1) if isinstance(t1, str) else t1
                        dt2 = dt_parse(t2) if isinstance(t2, str) else t2
                        diff_min = abs((dt2 - dt1).total_seconds() / 60)
                        if diff_min > self.boundary_timeout_minutes:
                            should_flush = True
                            flush_reason = f"time_gap_{diff_min:.0f}min"
                    except Exception:
                        pass

            # LLM boundary detection (runs periodically)
            if not should_flush and len(buffer) >= self.fast_path_batch_size and self.llm_call:
                try:
                    boundary = await self._detect_episode_boundary(buffer, msg)
                    if boundary.get("should_end"):
                        should_flush = True
                        flush_reason = "llm_boundary"
                except Exception as e:
                    logger.debug(f"Episode boundary detection skipped: {e}")

            # Flush if needed
            if should_flush:
                # Keep the current message in new buffer if it triggered the boundary
                flush_batch = list(buffer)
                if flush_reason == "llm_boundary":
                    # The last message triggered the boundary → include it in THIS episode
                    buffer.clear()
                else:
                    # Other reasons → flush old, keep new
                    buffer.clear()

                ep_id = await self._persist_episode(
                    flush_batch, user_id, agent_id, session_id
                )
                if ep_id:
                    created_ids.append(ep_id)

        # Always flush remaining on fast_path completion
        # (caller should invoke flush_remaining() separately for streaming use)

        return created_ids

    async def flush_remaining(
        self,
        user_id: str,
        agent_id: str,
        session_id: str = "",
    ) -> List[str]:
        """Flush any buffered messages into episodes."""
        buffer_key = (user_id, agent_id, session_id or "default")
        buffer = self._episode_buffer.pop(buffer_key, [])
        if not buffer:
            return []

        ep_id = await self._persist_episode(buffer, user_id, agent_id, session_id)
        return [ep_id] if ep_id else []

    # ------------------------------------------------------------------
    # Episode boundary detection
    # ------------------------------------------------------------------

    async def _detect_episode_boundary(
        self, buffer: List[dict], last_msg: dict
    ) -> dict:
        """LLM-based episode boundary detection."""
        buffer_text = "\n".join(
            f"[{i+1}] {m.get('content', str(m))}"
            for i, m in enumerate(buffer)
        )
        new_ts = last_msg.get("timestamp", "与上条相同")

        prompt = EPISODE_BOUNDARY_PROMPT.format(
            buffer_content=buffer_text,
            new_timestamp=str(new_ts),
        )

        resp = await self.llm_call(prompt)
        return json.loads(resp) if isinstance(resp, str) else resp

    # ------------------------------------------------------------------
    # Persist episode
    # ------------------------------------------------------------------

    async def _persist_episode(
        self,
        messages: List[dict],
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> Optional[str]:
        """Persist a batch of messages as a single Episode with embedding."""
        ep_id = f"ep_{uuid.uuid4().hex[:12]}"

        # Concatenate content
        content_lines = []
        timestamps = []
        for m in messages:
            role = m.get("role", "unknown")
            text = m.get("content", str(m))
            content_lines.append(f"[{role}]: {text}")
            ts = m.get("timestamp")
            if ts:
                timestamps.append(ts)

        content = "\n".join(content_lines)

        # Generate embedding
        embedding = None
        if self.embed_fn:
            try:
                emb_result = self.embed_fn(content)
                if asyncio.iscoroutine(emb_result):
                    emb_result = await emb_result
                embedding = emb_result
            except Exception as e:
                logger.warning(f"Embedding failed: {e}")

        # Timestamps
        start_time = None
        end_time = None
        if timestamps:
            try:
                from dateutil.parser import parse as dt_parse
                pts = []
                for t in timestamps:
                    pts.append(dt_parse(t) if isinstance(t, str) else t)
                start_time = min(pts).isoformat() if pts else None
                end_time = max(pts).isoformat() if pts else None
            except Exception:
                pass

        await _maybe_await(self.db.upsert_episode(
            id=ep_id,
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
            content=content,
            title="",
            summary="",
            start_time=start_time,
            end_time=end_time,
            embedding=embedding,
            token_count=len(content),
            processed=False,
        ))

        logger.info(f"Episode created: {ep_id} ({len(messages)} msgs)")
        return ep_id

    # =================================================================
    # Slow path: Episode → Entities + Atoms → Adjudicate → Persist
    # =================================================================

    async def slow_path(
        self,
        episode_id: str,
        user_id: str,
        agent_id: str,
    ) -> dict:
        """Full extraction pipeline for one Episode.

        Returns: {
            "entities_added": int, "atoms": {added, updated, deleted, noop}
        }
        """
        # Get episode
        ep = await _maybe_await(self.db.get_episode(episode_id))
        if not ep:
            logger.warning(f"Episode not found: {episode_id}")
            return {"entities_added": 0, "atoms": {"added": 0, "updated": 0, "deleted": 0, "noop": 0}}

        content = ep.get("content", "")

        # Step 1: LLM extraction (entities + atoms)
        extraction = await self._extract_entities_and_atoms(content, user_id, agent_id)

        # Step 2: Persist extracted entities, get ID mappings
        entity_map = await self._persist_entities(
            extraction.get("entities", []), user_id, agent_id
        )

        # Step 3: Adjudicate each atom against existing memories
        stats = {"added": 0, "updated": 0, "deleted": 0, "noop": 0}

        for atom_raw in extraction.get("atoms", []):
            # Map entity names → IDs
            subject_name = atom_raw.get("subject_entity_name", "")
            subj_id = self._resolve_entity(
                subject_name, atom_raw.get("subject_type"), entity_map,
                user_id, agent_id,
            )

            obj_id = None
            obj_val = atom_raw.get("object_value")
            obj_type = atom_raw.get("object_type", "literal")

            if obj_type == "entity":
                obj_name = atom_raw.get("object_entity_name", "")
                obj_id = self._resolve_entity(
                    obj_name, "entity", entity_map, user_id, agent_id
                )
                obj_val = None

            # Find existing similar atoms for adjudication
            atom_text = f"{atom_raw.get('predicate','')} {atom_raw.get('object_value','') or atom_raw.get('object_entity_name','')}"
            existing = await self._find_similar_atoms(atom_text, user_id, agent_id)

            # Adjudicate
            result = await self.adjudicator.adjudicate(
                candidate={
                    "subject_id": subj_id,
                    "predicate": atom_raw.get("predicate", ""),
                    "object_value": obj_val,
                    "object_id": obj_id,
                    "object_type": obj_type,
                    "confidence": float(atom_raw.get("confidence", 0.5)),
                    "importance": float(atom_raw.get("importance", 5)),
                    "evidence_span": atom_raw.get("evidence_span", ""),
                },
                existing_memories=existing,
                episode_summary=ep.get("title", "") or episode_id,
                llm_call=self.llm_call,
            )

            # Execute operation
            new_atom_id = await self._execute_adjudication(
                result, atom_raw, subj_id, obj_id, obj_val, obj_type,
                episode_id, user_id, agent_id,
            )
            # Track real atom_id for topic assignment (fixes MEMBER_OF bug)
            if new_atom_id:
                atom_raw["_persisted_id"] = new_atom_id

            op_map = {"add": "added", "update": "updated", "delete": "deleted", "noop": "noop"}
            stats[op_map.get(result.operation.lower(), "noop")] += 1

            # Log operation
            await _maybe_await(self.db.log_operation(
                id=f"op_{uuid.uuid4().hex[:12]}",
                operation=result.operation,
                target_id=result.target_memory_id,
                reason=result.reason,
                confidence=result.confidence,
                rule_triggered=result.rule_triggered,
                payload={},
            ))

        # Step 4: Create MENTIONS edges (Episode → Entity)
        all_subject_ids = set()
        for atom_raw in extraction.get("atoms", []):
            sname = atom_raw.get("subject_entity_name", "")
            sid = self._resolve_entity(sname, atom_raw.get("subject_type"), entity_map, user_id, agent_id)
            all_subject_ids.add(sid)
            if atom_raw.get("object_type") == "entity":
                oname = atom_raw.get("object_entity_name", "")
                oid = self._resolve_entity(oname, "entity", entity_map, user_id, agent_id)
                all_subject_ids.add(oid)

        for eid in all_subject_ids:
            if eid:
                await _maybe_await(self.db.create_edge(
                    rel_type="MENTIONS",
                    src_type="episode",
                    src_id=episode_id,
                    tgt_type="entity",
                    tgt_id=eid,
                    weight=1.0,
                    confidence=1.0,
                ))

        # Step 5: Topic assignment
        await self._assign_topics(
            extraction.get("entities", []),
            extraction.get("atoms", []),
            entity_map,
            user_id, agent_id,
        )

        # Step 6: Generate episode title + summary via LLM
        await self._summarize_episode(episode_id, content)

        # Mark episode as processed
        await _maybe_await(self.db.mark_episode_processed(episode_id))

        logger.info(
            f"Slow path done for {episode_id}: "
            f"entities={len(entity_map)}, atoms={stats}"
        )
        return {"entities_added": len(entity_map), "atoms": stats}

    # ------------------------------------------------------------------
    # JSON helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_llm_json(resp):
        """Parse an LLM JSON response, tolerating markdown fences."""
        if not isinstance(resp, str):
            return resp
        try:
            return json.loads(resp)
        except (json.JSONDecodeError, TypeError):
            cleaned = resp.strip()
            if cleaned.startswith("```"):
                lines = cleaned.splitlines()
                if lines and lines[0].strip().startswith("```"):
                    lines = lines[1:]
                if lines and lines[-1].strip() == "```":
                    lines = lines[:-1]
                cleaned = "\n".join(lines).strip()
            return json.loads(cleaned)

    # ------------------------------------------------------------------
    # Extraction
    # ------------------------------------------------------------------

    async def _extract_entities_and_atoms(
        self, content: str, user_id: str, agent_id: str
    ) -> dict:
        """LLM extraction of entities and memory atoms."""
        if not self.llm_call:
            return {"entities": [], "atoms": []}

        # Get existing entities for context
        existing_ents = await _maybe_await(self.db.get_entities(user_id, agent_id))
        existing_context = "\n".join(
            f"- [{e.get('entity_type','?')}] {e.get('name','?')} (id:{e['id'][:8]})"
            for e in existing_ents[:20]
        )

        prompt = EXTRACTION_PROMPT.format(
            content=content,
            existing_entities=existing_context or "（无已有实体）",
        )

        resp = await self.llm_call(prompt)
        try:
            data = self._parse_llm_json(resp)
        except (json.JSONDecodeError, TypeError):
            logger.warning(f"Failed to parse LLM extraction response: {str(resp)[:200]}")
            return {"entities": [], "atoms": []}
        return data

    # ------------------------------------------------------------------
    # Entity persistence
    # ------------------------------------------------------------------

    async def _persist_entities(
        self,
        entities: List[dict],
        user_id: str,
        agent_id: str,
    ) -> Dict[str, str]:
        """Persist entities and return {name → id} mapping."""
        entity_map: Dict[str, str] = {}

        for ent in entities:
            eid = f"ent_{uuid.uuid4().hex[:12]}"
            name = ent.get("name", "")
            emb = None

            if self.embed_fn:
                try:
                    emb_result = self.embed_fn(f"{ent.get('entity_type','')} {name} {ent.get('summary','')}")
                    if asyncio.iscoroutine(emb_result):
                        emb_result = await emb_result
                    emb = emb_result
                except Exception:
                    pass

            # Check if entity already exists
            existing = await _maybe_await(self.db.find_entity(name, user_id, agent_id))
            if existing:
                entity_map[name] = existing["id"]
                # Merge aliases
                if name != existing.get("name", ""):
                    aliases = existing.get("aliases", []) or []
                    if name not in aliases:
                        aliases.append(name)
                    await _maybe_await(self.db.update_entity_aliases(existing["id"], aliases))
            else:
                await _maybe_await(self.db.upsert_entity(
                    id=eid,
                    user_id=user_id,
                    agent_id=agent_id,
                    entity_type=ent.get("entity_type", "unknown"),
                    name=name,
                    canonical_name=ent.get("canonical_name", name),
                    summary=ent.get("summary", ""),
                    embedding=emb,
                ))
                entity_map[name] = eid

        return entity_map

    # ------------------------------------------------------------------
    # Entity resolution
    # ------------------------------------------------------------------

    def _resolve_entity(
        self,
        name: str,
        entity_type: str,
        entity_map: Dict[str, str],
        user_id: str,
        agent_id: str,
    ) -> str:
        """Resolve an entity name to its ID.

        Priority: entity_map → user_info → generate reasonable ID.
        """
        if name and name in entity_map:
            return entity_map[name]

        if entity_type == "user":
            # Return user_id directly for user references
            return user_id

        # Generate a stable-ish ID for unresolved references
        safe = name.replace(" ", "_").replace("/", "_")[:30] if name else "unknown"
        return f"ref_{safe}"

    # ------------------------------------------------------------------
    # Find similar atoms for adjudication
    # ------------------------------------------------------------------

    async def _find_similar_atoms(
        self, text: str, user_id: str, agent_id: str
    ) -> List[dict]:
        """Find existing atoms similar to the candidate."""
        atoms = []
        # Vector search
        if self.embed_fn:
            try:
                emb = self.embed_fn(text)
                if asyncio.iscoroutine(emb):
                    emb = await emb
                atoms = await _maybe_await(self.db.search_similar_atoms(
                    emb, user_id, agent_id, top_k=5
                ))
            except Exception:
                pass

        # Text fallback
        if not atoms:
            try:
                atoms = await _maybe_await(self.db.search_atoms_by_text(
                    text, user_id, agent_id, limit=5
                ))
            except Exception:
                pass

        return atoms

    # ------------------------------------------------------------------
    # Execute adjudication decision
    # ------------------------------------------------------------------

    async def _execute_adjudication(
        self,
        result,
        atom_raw: dict,
        subj_id: str,
        obj_id: Optional[str],
        obj_val: Optional[str],
        obj_type: str,
        episode_id: str,
        user_id: str,
        agent_id: str,
    ) -> Optional[str]:
        """Execute adjudication decision. Returns the new atom_id if an atom
        was created (ADD/UPDATE), otherwise None (DELETE/NOOP).
        """
        op = result.operation
        atom_id = f"atm_{uuid.uuid4().hex[:12]}"
        confidence = float(atom_raw.get("confidence", 0.5))
        importance = float(atom_raw.get("importance", 5))

        if op == "ADD":
            await _maybe_await(self.db.upsert_atom(
                id=atom_id,
                user_id=user_id,
                agent_id=agent_id,
                subject_id=subj_id,
                subject_type=atom_raw.get("subject_type", "entity"),
                predicate=atom_raw.get("predicate", ""),
                predicate_en=atom_raw.get("predicate_en"),
                object_id=obj_id,
                object_type=obj_type,
                object_value=obj_val,
                episode_id=episode_id,
                evidence_spans=json.dumps([atom_raw.get("evidence_span", "")]),
                confidence=confidence,
                importance=importance,
                time_value=atom_raw.get("time_value"),
                time_granularity=atom_raw.get("time_granularity"),
            ))
            # Create HAS_CONTEXT edge (auxiliary, for source tracing)
            await _maybe_await(self.db.create_edge(
                "HAS_CONTEXT", "memory_atom", atom_id,
                "episode", episode_id, weight=1.0, confidence=1.0,
            ))
            return atom_id

        elif op == "UPDATE":
            old_id = result.target_memory_id
            if old_id:
                # Create new atom with superseded chain
                await _maybe_await(self.db.upsert_atom(
                    id=atom_id,
                    user_id=user_id,
                    agent_id=agent_id,
                    subject_id=subj_id,
                    subject_type=atom_raw.get("subject_type", "entity"),
                    predicate=atom_raw.get("predicate", ""),
                    predicate_en=atom_raw.get("predicate_en"),
                    object_id=obj_id,
                    object_type=obj_type,
                    object_value=obj_val,
                    episode_id=episode_id,
                    evidence_spans=json.dumps([atom_raw.get("evidence_span", "")]),
                    confidence=confidence,
                    importance=importance,
                    version=1,
                    time_value=atom_raw.get("time_value"),
                    time_granularity=atom_raw.get("time_granularity"),
                ))
                # Mark old atom as superseded
                await _maybe_await(self.db.supersede_atom(old_id, atom_id))
                # Create SUPERSEDES edge
                await _maybe_await(self.db.create_edge(
                    "SUPERSEDES", "memory_atom", atom_id,
                    "memory_atom", old_id, weight=1.0, confidence=confidence,
                ))
                return atom_id

        elif op == "DELETE":
            if result.target_memory_id:
                await _maybe_await(self.db.tombstone_atom(result.target_memory_id))

        # NOOP: do nothing
        return None

    # ------------------------------------------------------------------
    # Topic assignment
    # ------------------------------------------------------------------

    async def _assign_topics(
        self,
        entities: List[dict],
        atoms: List[dict],
        entity_map: Dict[str, str],
        user_id: str,
        agent_id: str,
    ):
        """Assign entities and atoms to topics using LLM."""
        if not self.llm_call or (not entities and not atoms):
            return

        # Get existing topics
        existing_topics = await _maybe_await(self.db.get_topics(user_id, agent_id))
        topics_text = "\n".join(
            f"- id={t['id'][:8]}, name={t.get('name','')}, summary={t.get('summary','')}"
            for t in existing_topics[:20]
        )

        # Summarize new atoms
        atoms_summary = "\n".join(
            f"[{i}] (atom) {a.get('predicate','')} → {a.get('object_value','') or a.get('object_entity_name','')}"
            for i, a in enumerate(atoms[:20])
        )

        entities_summary = "\n".join(
            f"[{i}] (entity) [{e.get('entity_type','?')}] {e.get('name','')} : {e.get('summary','')}"
            for i, e in enumerate(entities[:20])
        )

        prompt = TOPIC_ASSIGNMENT_PROMPT.format(
            existing_topics=topics_text or "（无已有主题）",
            new_atoms_summary=atoms_summary or "（无新原子）",
            new_entities_summary=entities_summary or "（无新实体）",
        )

        try:
            resp = await self.llm_call(prompt)
            data = self._parse_llm_json(resp)

            # Map temporary indices to real IDs
            atom_idx_map = {}
            for i, a in enumerate(atoms[:20]):
                # FIX: use the real persisted atom_id (set by _execute_adjudication),
                # not the subject_id. Previously MEMBER_OF edges linked topics to
                # entities instead of atoms, making topic-first retrieval fail.
                real_atom_id = a.get("_persisted_id")
                if real_atom_id:
                    atom_idx_map[str(i)] = {"type": "memory_atom", "id": real_atom_id}
                else:
                    # Fallback for atoms that were NOOP/DELETE (no id) — skip
                    atom_idx_map[str(i)] = None

            entity_idx_map = {}
            for i, e in enumerate(entities[:20]):
                name = e.get("name", "")
                ent_id = entity_map.get(name, f"ent_unknown_{i}")
                entity_idx_map[str(i)] = {"type": "entity", "id": ent_id}

            # Process topic operations
            for op in data.get("topic_operations", []):
                if op.get("action") == "create_new":
                    topic_id = await self._create_topic(
                        op.get("new_topic_name", ""),
                        op.get("new_topic_summary", ""),
                        user_id, agent_id,
                    )
                    if topic_id:
                        await self._link_members_to_topic(
                            topic_id, op.get("members", []),
                            atom_idx_map, entity_idx_map,
                        )
                elif op.get("action") == "assign_existing":
                    topic_id = op.get("target_topic_id")
                    if topic_id:
                        await self._link_members_to_topic(
                            topic_id, op.get("members", []),
                            atom_idx_map, entity_idx_map,
                        )
        except Exception as e:
            logger.warning(f"Topic assignment failed: {e}")

    async def _create_topic(
        self, name: str, summary: str, user_id: str, agent_id: str
    ) -> Optional[str]:
        if not name:
            return None
        topic_id = f"tpc_{uuid.uuid4().hex[:12]}"

        emb = None
        if self.embed_fn:
            try:
                emb_result = self.embed_fn(f"{name} {summary}")
                if asyncio.iscoroutine(emb_result):
                    emb_result = await emb_result
                emb = emb_result
            except Exception:
                pass

        await _maybe_await(self.db.upsert_topic(
            id=topic_id, user_id=user_id, agent_id=agent_id,
            name=name, label=name, summary=summary,
            centroid_vec=emb,
        ))
        return topic_id

    async def _link_members_to_topic(
        self,
        topic_id: str,
        members: List[dict],
        atom_idx_map: dict,
        entity_idx_map: dict,
    ):
        for m in members:
            midx = str(m.get("member_id", ""))
            mtype = m.get("member_type", "memory_atom")
            weight = float(m.get("weight", 1.0))

            # Resolve actual ID from index map
            resolved = None
            actual_type = mtype
            if mtype == "memory_atom":
                resolved = atom_idx_map.get(midx)
            elif mtype == "entity":
                resolved = entity_idx_map.get(midx)

            if resolved:  # resolved may be None for NOOP/DELETE atoms
                actual_id = resolved["id"]
                actual_type = resolved["type"]

                await _maybe_await(self.db.create_edge(
                    rel_type="MEMBER_OF",
                    src_type=actual_type,
                    src_id=actual_id,
                    tgt_type="topic",
                    tgt_id=topic_id,
                    weight=weight,
                    confidence=0.7,
                ))

    # ------------------------------------------------------------------
    # Episode summarization
    # ------------------------------------------------------------------

    async def _summarize_episode(self, episode_id: str, content: str):
        """Generate title and summary for episode via simple LLM call."""
        if not self.llm_call:
            return

        prompt = f"""为以下对话片段生成简短标题和摘要（各不超过50字）。

对话内容：
{content[:2000]}

输出JSON：
{{"title": "简短标题", "summary": "简短摘要"}}"""

        try:
            resp = await self.llm_call(prompt)
            data = self._parse_llm_json(resp)
            await _maybe_await(self.db.update_episode_meta(
                episode_id,
                title=data.get("title", ""),
                summary=data.get("summary", ""),
            ))
        except Exception:
            pass

    # =================================================================
    # Optional: Causal relation detection between episodes
    # =================================================================

    async def detect_causal_links(
        self, episode_ids: Sequence[str], user_id: str, agent_id: str
    ):
        """Post-hoc causal relation detection.

        Optimization over previous version:
        - **Window-based**: compares ALL pairs within a sliding window (not just adjacent).
          Non-adjacent episodes can have causal links (e.g., ep1 causes ep5).
        - **Atom-level CAUSES**: within the same episode, detects causal links between
          atoms of different entities.

        Scalability: for large episode sets, use a configurable window_size.
        """
        if not self.llm_call or len(episode_ids) < 2:
            return

        # Configurable: how many episodes to look back
        causal_window = getattr(self.config, "causal_window", 3)

        # Pre-fetch all episodes for window comparison
        episodes: dict = {}
        for ep_id in episode_ids:
            ep = await _maybe_await(self.db.get_episode(ep_id))
            if ep:
                episodes[ep_id] = ep

        # ------------------------------------------------------------------
        # 1. Episode-level CAUSES: window-based pairwise detection
        # ------------------------------------------------------------------
        for i, ep_a_id in enumerate(episode_ids):
            ep_a = episodes.get(ep_a_id)
            if not ep_a:
                continue

            # Check against episodes within window (i+1 to i+causal_window)
            window_end = min(i + causal_window + 1, len(episode_ids))
            for j in range(i + 1, window_end):
                ep_b_id = episode_ids[j]
                ep_b = episodes.get(ep_b_id)
                if not ep_b:
                    continue

                # Skip if CAUSES edge already exists between these two
                existing = await _maybe_await(self.db.get_edges(
                    src_type="episode", src_id=ep_a_id,
                    tgt_type="episode", tgt_id=ep_b_id,
                    rel_type="CAUSES",
                ))
                existing_rev = await _maybe_await(self.db.get_edges(
                    src_type="episode", src_id=ep_b_id,
                    tgt_type="episode", tgt_id=ep_a_id,
                    rel_type="CAUSES",
                ))
                if existing or existing_rev:
                    continue  # already detected

                prompt = CAUSAL_DETECTION_PROMPT.format(
                    source_event=ep_a.get("summary", ep_a.get("content", "")[:500]),
                    target_event=ep_b.get("summary", ep_b.get("content", "")[:500]),
                )

                try:
                    resp = await self.llm_call(prompt)
                    data = json.loads(resp) if isinstance(resp, str) else resp
                    if data.get("has_causal") and float(data.get("confidence", 0)) > 0.6:
                        direction = data.get("direction", "source_to_target")
                        if direction == "source_to_target":
                            await _maybe_await(self.db.create_edge(
                                "CAUSES", "episode", ep_a["id"],
                                "episode", ep_b["id"],
                                weight=float(data.get("confidence", 0.6)),
                                confidence=float(data.get("confidence", 0.6)),
                                evidence_text=data.get("description", ""),
                            ))
                        elif direction == "target_to_source":
                            await _maybe_await(self.db.create_edge(
                                "CAUSES", "episode", ep_b["id"],
                                "episode", ep_a["id"],
                                weight=float(data.get("confidence", 0.6)),
                                confidence=float(data.get("confidence", 0.6)),
                                evidence_text=data.get("description", ""),
                            ))
                except Exception as e:
                    logger.debug(f"Causal detection ep {ep_a_id[:8]} → {ep_b_id[:8]}: {e}")

        # ------------------------------------------------------------------
        # 2. Atom-level CAUSES within each episode
        # ------------------------------------------------------------------
        await self._detect_atom_causal_links(episode_ids, user_id, agent_id)

    async def _detect_atom_causal_links(
        self, episode_ids: Sequence[str], user_id: str, agent_id: str
    ):
        """Detect causal links between atoms WITHIN the same episode.

        Atoms from different entities in the same episode often have implicit
        causal relationships (e.g., "user saw news X" → "user decided to sell Y").
        This was previously missing from the architecture.

        To bound LLM calls: only check atoms with importance >= 7.
        """
        if not self.llm_call:
            return

        for ep_id in episode_ids:
            try:
                atoms = await _maybe_await(self.db.get_episode_atoms(ep_id, user_id, agent_id))
            except Exception:
                continue

            if len(atoms) < 2:
                continue

            # Filter to high-importance atoms only (heuristic to reduce pairs)
            high_atoms = [a for a in atoms if float(a.get("importance", 0)) >= 6]
            if len(high_atoms) < 2:
                continue

            # Pairwise comparison of high-importance atoms
            for i in range(len(high_atoms)):
                for j in range(i + 1, len(high_atoms)):
                    a = high_atoms[i]
                    b = high_atoms[j]

                    # Skip if same subject (self-causal unlikely)
                    if a.get("subject_id") == b.get("subject_id"):
                        continue

                    # Skip if already connected
                    existing = await _maybe_await(self.db.get_atom_edges(a["id"]))
                    already_linked = any(
                        (e.get("tgt_id") == b["id"] or e.get("src_id") == b["id"])
                        and e.get("rel_type") == "CAUSES"
                        for e in existing
                    )
                    if already_linked:
                        continue

                    # Build prompt from atom triples
                    a_desc = f"{a.get('subject_id','')} {a.get('predicate','')} {a.get('object_value','') or a.get('object_id','')}"
                    b_desc = f"{b.get('subject_id','')} {b.get('predicate','')} {b.get('object_value','') or b.get('object_id','')}"

                    prompt = CAUSAL_DETECTION_PROMPT.format(
                        source_event=a_desc,
                        target_event=b_desc,
                    )

                    try:
                        resp = await self.llm_call(prompt)
                        data = json.loads(resp) if isinstance(resp, str) else resp
                        if data.get("has_causal") and float(data.get("confidence", 0)) > 0.65:
                            direction = data.get("direction", "source_to_target")
                            if direction == "source_to_target":
                                await _maybe_await(self.db.create_edge(
                                    "CAUSES", "memory_atom", a["id"],
                                    "memory_atom", b["id"],
                                    weight=float(data.get("confidence", 0.6)),
                                    confidence=float(data.get("confidence", 0.6)),
                                    evidence_text=data.get("description", ""),
                                ))
                            elif direction == "target_to_source":
                                await _maybe_await(self.db.create_edge(
                                    "CAUSES", "memory_atom", b["id"],
                                    "memory_atom", a["id"],
                                    weight=float(data.get("confidence", 0.6)),
                                    confidence=float(data.get("confidence", 0.6)),
                                    evidence_text=data.get("description", ""),
                                ))
                    except Exception as e:
                        logger.debug(f"Atom causal {a['id'][:8]} → {b['id'][:8]}: {e}")