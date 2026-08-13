# -*- coding: utf-8 -*-
"""Async PostgreSQL + pgvector database client for PCMG-Lite.

Provides full CRUD for all 5 core object types + unified memory_edge table.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional, Sequence

import asyncpg
import numpy as np

from .schema import ALL_SCHEMA_STATEMENTS

logger = logging.getLogger(__name__)


class GraphDB:
    """Async DB client for PCMG-Lite on PostgreSQL with pgvector."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 5432,
        database: str = "pcmg_memory",
        user: str = "postgres",
        password: str = "postgres",
        vector_dim: int = 1536,
        pool_min: int = 2,
        pool_max: int = 10,
    ):
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self.password = password
        self.vector_dim = vector_dim
        self.pool: Optional[asyncpg.Pool] = None
        self._pool_min = pool_min
        self._pool_max = pool_max

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    async def connect(self) -> asyncpg.Pool:
        if self.pool is not None:
            return self.pool

        self.pool = await asyncpg.create_pool(
            host=self.host,
            port=self.port,
            database=self.database,
            user=self.user,
            password=self.password,
            min_size=self._pool_min,
            max_size=self._pool_max,
        )

        # Run schema
        async with self.pool.acquire() as conn:
            for stmt in ALL_SCHEMA_STATEMENTS:
                try:
                    await conn.execute(stmt)
                except Exception as e:
                    logger.warning(f"Schema exec: {e}")

        logger.info(f"GraphDB connected to {self.host}:{self.port}/{self.database}")
        return self.pool

    async def close(self):
        if self.pool:
            await self.pool.close()
            self.pool = None

    # ==================================================================
    # Episode
    # ==================================================================

    async def upsert_episode(
        self,
        id: str,
        user_id: str,
        agent_id: str,
        session_id: str,
        content: str,
        title: str = "",
        summary: str = "",
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        embedding: Optional[list] = None,
        token_count: int = 0,
        processed: bool = False,
    ):
        emb_str = _serialize_vector(embedding) if embedding else None
        async with self.pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO episode (id, user_id, agent_id, session_id,
                   content, title, summary, start_time, end_time, embedding,
                   token_count, processed)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
                   ON CONFLICT (id) DO UPDATE SET
                   content=EXCLUDED.content, title=EXCLUDED.title,
                   summary=EXCLUDED.summary, processed=EXCLUDED.processed,
                   updated_at=now()""",
                id, user_id, agent_id, session_id,
                content, title, summary, start_time, end_time,
                emb_str, token_count, processed,
            )

    async def get_episode(self, episode_id: str) -> Optional[dict]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM episode WHERE id=$1", episode_id
            )
            return dict(row) if row else None

    async def update_episode_meta(
        self, episode_id: str, title: str = "", summary: str = ""
    ):
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE episode SET title=$2, summary=$3, updated_at=now() WHERE id=$1",
                episode_id, title, summary,
            )

    async def mark_episode_processed(self, episode_id: str):
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE episode SET processed=true, updated_at=now() WHERE id=$1",
                episode_id,
            )

    # ==================================================================
    # MemoryAtom
    # ==================================================================

    async def upsert_atom(
        self,
        id: str,
        user_id: str,
        agent_id: str,
        subject_id: str,
        subject_type: str,
        predicate: str,
        object_id: Optional[str] = None,
        object_type: str = "literal",
        object_value: Optional[str] = None,
        episode_id: str = "",
        evidence_spans: str = "[]",
        confidence: float = 0.5,
        importance: float = 0.5,
        version: int = 1,
        embedding: Optional[list] = None,
    ):
        emb_str = _serialize_vector(embedding) if embedding else None
        async with self.pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO memory_atom (id, user_id, agent_id,
                   subject_id, subject_type, predicate,
                   object_id, object_type, object_value,
                   episode_id, evidence_spans, confidence,
                   importance, version, embedding)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
                   ON CONFLICT (id) DO UPDATE SET
                   predicate=EXCLUDED.predicate,
                   object_value=EXCLUDED.object_value,
                   confidence=EXCLUDED.confidence,
                   importance=EXCLUDED.importance,
                   updated_at=now()""",
                id, user_id, agent_id,
                subject_id, subject_type, predicate,
                object_id, object_type, object_value,
                episode_id, evidence_spans, confidence,
                importance, version, emb_str,
            )

    async def get_atom(self, atom_id: str) -> Optional[dict]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM memory_atom WHERE id=$1", atom_id
            )
            return dict(row) if row else None

    async def supersede_atom(self, old_id: str, new_id: str):
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE memory_atom SET status='superseded', superseded_by=$2, updated_at=now() WHERE id=$1",
                old_id, new_id,
            )

    async def tombstone_atom(self, atom_id: str):
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE memory_atom SET status='tombstoned', updated_at=now() WHERE id=$1",
                atom_id,
            )

    async def search_similar_atoms(
        self, embedding: list, user_id: str, agent_id: str, top_k: int = 10
    ) -> List[dict]:
        emb_str = _serialize_vector(embedding)
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT *, 1 - (embedding <=> $1) AS _similarity
                   FROM memory_atom
                   WHERE user_id=$2 AND agent_id=$3 AND status='active'
                     AND embedding IS NOT NULL
                   ORDER BY embedding <=> $1
                   LIMIT $4""",
                emb_str, user_id, agent_id, top_k,
            )
        return [dict(r) for r in rows]

    async def search_atoms_by_text(
        self, query: str, user_id: str, agent_id: str, limit: int = 20
    ) -> List[dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT * FROM memory_atom
                   WHERE user_id=$2 AND agent_id=$3 AND status='active'
                     AND (predicate ILIKE $1 OR object_value ILIKE $1)
                   ORDER BY importance DESC, confidence DESC
                   LIMIT $4""",
                f"%{query}%", user_id, agent_id, limit,
            )
        return [dict(r) for r in rows]

    async def get_atom_edges(self, atom_id: str) -> List[dict]:
        """Get all edges where this atom is source or target."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT * FROM memory_edge
                   WHERE status='active'
                     AND ((src_type='memory_atom' AND src_id=$1)
                       OR (tgt_type='memory_atom' AND tgt_id=$1))""",
                atom_id,
            )
        return [dict(r) for r in rows]

    # ==================================================================
    # Entity
    # ==================================================================

    async def upsert_entity(
        self,
        id: str,
        user_id: str,
        agent_id: str,
        entity_type: str,
        name: str,
        canonical_name: str = "",
        summary: str = "",
        aliases: Optional[list] = None,
        embedding: Optional[list] = None,
    ):
        emb_str = _serialize_vector(embedding) if embedding else None
        alias_arr = aliases or []
        async with self.pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO entity (id, user_id, agent_id, entity_type,
                   name, canonical_name, summary, aliases, embedding)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
                   ON CONFLICT (user_id, agent_id, entity_type, name) DO UPDATE SET
                   canonical_name=COALESCE(NULLIF(EXCLUDED.canonical_name,''), entity.canonical_name),
                   summary=COALESCE(NULLIF(EXCLUDED.summary,''), entity.summary),
                   aliases=entity.aliases || EXCLUDED.aliases,
                   updated_at=now()""",
                id, user_id, agent_id, entity_type,
                name, canonical_name, summary, alias_arr, emb_str,
            )

    async def find_entity(
        self, name: str, user_id: str, agent_id: str
    ) -> Optional[dict]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT * FROM entity
                   WHERE user_id=$1 AND agent_id=$2
                     AND (name=$3 OR $3 = ANY(aliases))
                   LIMIT 1""",
                user_id, agent_id, name,
            )
        return dict(row) if row else None

    async def get_entities(
        self, user_id: str, agent_id: str
    ) -> List[dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM entity WHERE user_id=$1 AND agent_id=$2 ORDER BY updated_at DESC",
                user_id, agent_id,
            )
        return [dict(r) for r in rows]

    async def update_entity_aliases(
        self, entity_id: str, aliases: list
    ):
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE entity SET aliases=$2, updated_at=now() WHERE id=$1",
                entity_id, aliases,
            )

    # ==================================================================
    # Topic
    # ==================================================================

    async def upsert_topic(
        self,
        id: str,
        user_id: str,
        agent_id: str,
        name: str,
        label: str = "",
        summary: str = "",
        centroid_vec: Optional[list] = None,
    ):
        emb_str = _serialize_vector(centroid_vec) if centroid_vec else None
        async with self.pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO topic (id, user_id, agent_id, name, label,
                   summary, centroid_vec)
                   VALUES ($1,$2,$3,$4,$5,$6,$7)
                   ON CONFLICT (user_id, agent_id, name) DO UPDATE SET
                   summary=COALESCE(NULLIF(EXCLUDED.summary,''), topic.summary),
                   updated_at=now()""",
                id, user_id, agent_id, name, label, summary, emb_str,
            )

    async def get_topics(
        self, user_id: str, agent_id: str
    ) -> List[dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM topic WHERE user_id=$1 AND agent_id=$2 AND status='active' ORDER BY member_count DESC",
                user_id, agent_id,
            )
        return [dict(r) for r in rows]

    async def search_topics_by_vector(
        self, embedding: list, user_id: str, agent_id: str, top_k: int = 5
    ) -> List[dict]:
        emb_str = _serialize_vector(embedding)
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT *, 1 - (centroid_vec <=> $1) AS _similarity
                   FROM topic
                   WHERE user_id=$2 AND agent_id=$3 AND status='active'
                     AND centroid_vec IS NOT NULL
                   ORDER BY centroid_vec <=> $1
                   LIMIT $4""",
                emb_str, user_id, agent_id, top_k,
            )
        return [dict(r) for r in rows]

    async def search_topics_by_text(
        self, text: str, user_id: str, agent_id: str
    ) -> List[dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT * FROM topic
                   WHERE user_id=$2 AND agent_id=$3 AND status='active'
                     AND (name ILIKE $1 OR summary ILIKE $1)
                   ORDER BY member_count DESC""",
                f"%{text}%", user_id, agent_id,
            )
        return [dict(r) for r in rows]

    async def get_topic_entities(self, topic_id: str) -> List[dict]:
        """Get entities belonging to a topic via MEMBER_OF edges."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT e.* FROM entity e
                   INNER JOIN memory_edge me
                     ON me.tgt_type='topic' AND me.tgt_id=$1
                    AND me.src_type='entity' AND me.src_id=e.id
                    AND me.rel_type='MEMBER_OF' AND me.status='active'
                   WHERE e.id IS NOT NULL""",
                topic_id,
            )
        return [dict(r) for r in rows]

    async def get_topic_atoms(
        self, topic_ids: List[str], user_id: str, agent_id: str
    ) -> List[dict]:
        """Get atoms in given topics via MEMBER_OF edges."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT DISTINCT ma.* FROM memory_atom ma
                   INNER JOIN memory_edge me
                     ON me.rel_type='MEMBER_OF' AND me.status='active'
                    AND me.src_type='memory_atom' AND me.src_id=ma.id
                    AND me.tgt_type='topic' AND me.tgt_id = ANY($1::text[])
                   WHERE ma.user_id=$2 AND ma.agent_id=$3 AND ma.status='active'
                   ORDER BY ma.importance DESC""",
                topic_ids, user_id, agent_id,
            )
        return [dict(r) for r in rows]

    async def get_entity_atoms(
        self, entity_ids: List[str], user_id: str, agent_id: str
    ) -> List[dict]:
        """Get atoms linked to given entities via ABOUT or MENTIONS."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT DISTINCT ma.* FROM memory_atom ma
                   INNER JOIN memory_edge me
                     ON me.status='active'
                    AND ((me.rel_type='ABOUT' AND me.tgt_type='entity' AND me.tgt_id = ANY($1::text[]) AND me.src_type='memory_atom' AND me.src_id=ma.id)
                      OR (me.rel_type='MENTIONS' AND me.tgt_type='entity' AND me.tgt_id = ANY($1::text[]) AND me.src_type='episode' AND me.src_id=ma.episode_id))
                   WHERE ma.user_id=$2 AND ma.agent_id=$3 AND ma.status='active'
                   ORDER BY ma.importance DESC""",
                entity_ids, user_id, agent_id,
            )
        return [dict(r) for r in rows]

    # ==================================================================
    # Unified edge operations (6 stable + auxiliary)
    # ==================================================================

    async def create_edge(
        self,
        rel_type: str,
        src_type: str,
        src_id: str,
        tgt_type: str,
        tgt_id: str,
        weight: float = 1.0,
        confidence: float = 1.0,
        evidence_text: str = "",
        metadata: dict = None,
    ) -> str:
        """Create a memory edge. Uses ON CONFLICT to avoid duplicates."""
        import uuid
        edge_id = f"edg_{uuid.uuid4().hex[:12]}"
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)

        async with self.pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO memory_edge
                   (id, rel_type, src_type, src_id, tgt_type, tgt_id,
                    weight, confidence, evidence_text, metadata)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
                   ON CONFLICT (rel_type, src_type, src_id, tgt_type, tgt_id)
                   DO UPDATE SET weight=EXCLUDED.weight,
                                 confidence=EXCLUDED.confidence,
                                 metadata=EXCLUDED.metadata,
                                 status='active'""",
                edge_id, rel_type, src_type, src_id, tgt_type, tgt_id,
                weight, confidence, evidence_text, meta_json,
            )
        return edge_id

    async def get_edges(
        self,
        src_type: Optional[str] = None,
        src_id: Optional[str] = None,
        tgt_type: Optional[str] = None,
        tgt_id: Optional[str] = None,
        rel_type: Optional[str] = None,
    ) -> List[dict]:
        clauses = ["status='active'"]
        values = []
        idx = 1

        if src_type:
            clauses.append(f"src_type=${idx}")
            values.append(src_type)
            idx += 1
        if src_id:
            clauses.append(f"src_id=${idx}")
            values.append(src_id)
            idx += 1
        if tgt_type:
            clauses.append(f"tgt_type=${idx}")
            values.append(tgt_type)
            idx += 1
        if tgt_id:
            clauses.append(f"tgt_id=${idx}")
            values.append(tgt_id)
            idx += 1
        if rel_type:
            clauses.append(f"rel_type=${idx}")
            values.append(rel_type)
            idx += 1

        query = f"SELECT * FROM memory_edge WHERE {' AND '.join(clauses)}"

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(query, *values)
        return [dict(r) for r in rows]

    async def get_episode_chain(
        self, episode_id: str, max_depth: int = 5
    ) -> List[dict]:
        """Get PRECEDES chain from a given episode (forward only)."""
        visited = set()
        chain = []
        current = episode_id

        for _ in range(max_depth):
            if current in visited:
                break
            visited.add(current)

            edges = await self.get_edges(
                src_type="episode", src_id=current, rel_type="PRECEDES"
            )
            if not edges:
                break

            next_ep_id = edges[0].get("tgt_id", "")
            ep = await self.get_episode(next_ep_id)
            if ep:
                chain.append(ep)
            current = next_ep_id

        return chain

    # ==================================================================
    # Operation log
    # ==================================================================

    async def log_operation(
        self,
        id: str,
        operation: str,
        target_id: Optional[str] = None,
        reason: str = "",
        confidence: float = 0.0,
        evidence_ids: Optional[list] = None,
        rule_triggered: str = "",
        payload: dict = None,
    ):
        ev_ids = evidence_ids or []
        payload_json = json.dumps(payload or {}, ensure_ascii=False)

        async with self.pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO memory_operation_log
                   (id, operation, target_id, reason, confidence,
                    evidence_ids, rule_triggered, payload)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8)""",
                id, operation, target_id, reason, confidence,
                ev_ids, rule_triggered, payload_json,
            )

    # ==================================================================
    # UserInfo
    # ==================================================================

    async def upsert_user_info(
        self,
        id: str,
        user_id: str,
        agent_id: str,
        attr_name: str,
        attr_value: str,
        value_type: str = "string",
        confidence: float = 1.0,
        is_static: bool = False,
    ):
        async with self.pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO user_info (id, user_id, agent_id,
                   attr_name, attr_value, value_type, confidence, is_static)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                   ON CONFLICT (user_id, agent_id, attr_name) DO UPDATE SET
                   attr_value=EXCLUDED.attr_value, confidence=EXCLUDED.confidence,
                   updated_at=now()""",
                id, user_id, agent_id,
                attr_name, attr_value, value_type, confidence, is_static,
            )


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _serialize_vector(vec: list) -> str:
    """Serialize a Python list into pgvector-compatible string."""
    if vec is None:
        return None
    return "[" + ",".join(str(float(v)) for v in vec) + "]"
