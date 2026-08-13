# -*- coding: utf-8 -*-
"""SQLite-based database client for PCMG-Lite development/testing.

Aligned with the unified memory_edge table (6 stable + auxiliary relations).
Same API surface as the PostgreSQL GraphDB.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import uuid
from threading import Lock
from typing import Any, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SQLite schema (mirrors PostgreSQL schema minus vector indexes)
# ---------------------------------------------------------------------------

SQLITE_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS evidence (
        id TEXT PRIMARY KEY, source_uri TEXT NOT NULL, biz_key TEXT,
        content_version TEXT DEFAULT '1.0', event_time TEXT,
        checksum TEXT NOT NULL, acl TEXT DEFAULT '{}', meta TEXT DEFAULT '{}',
        created_at TEXT DEFAULT (datetime('now')), deleted_at TEXT,
        UNIQUE(source_uri, checksum)
    )""",
    """CREATE TABLE IF NOT EXISTS episode (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, agent_id TEXT NOT NULL,
        session_id TEXT DEFAULT '', run_id TEXT DEFAULT '',
        content TEXT NOT NULL, title TEXT DEFAULT '', summary TEXT DEFAULT '',
        start_time TEXT, end_time TEXT, embedding TEXT,
        token_count INTEGER DEFAULT 0, processed INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')), meta TEXT DEFAULT '{}'
    )""",
    """CREATE TABLE IF NOT EXISTS memory_atom (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, agent_id TEXT NOT NULL,
        subject_id TEXT NOT NULL, subject_type TEXT NOT NULL,
        predicate TEXT NOT NULL, predicate_en TEXT,
        object_id TEXT, object_type TEXT,
        object_value TEXT, episode_id TEXT NOT NULL,
        evidence_spans TEXT DEFAULT '[]', confidence REAL DEFAULT 0.5,
        evidence_quality REAL DEFAULT 0.5,
        valid_from TEXT, valid_until TEXT,
        time_value TEXT,
        time_granularity TEXT,
        status TEXT DEFAULT 'active', version INTEGER DEFAULT 1,
        superseded_by TEXT,
        importance REAL DEFAULT 0.5, last_confirmed TEXT DEFAULT (datetime('now')),
        embedding TEXT, created_at TEXT DEFAULT (datetime('now')),
        updated_at TEXT DEFAULT (datetime('now')), meta TEXT DEFAULT '{}'
    )""",
    """CREATE TABLE IF NOT EXISTS entity (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, agent_id TEXT NOT NULL,
        entity_type TEXT NOT NULL, name TEXT NOT NULL,
        canonical_name TEXT DEFAULT '', summary TEXT DEFAULT '',
        aliases TEXT DEFAULT '[]', external_key TEXT,
        embedding TEXT, created_at TEXT DEFAULT (datetime('now')),
        updated_at TEXT DEFAULT (datetime('now')), meta TEXT DEFAULT '{}',
        UNIQUE(user_id, agent_id, entity_type, name)
    )""",
    """CREATE TABLE IF NOT EXISTS topic (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, agent_id TEXT NOT NULL,
        name TEXT NOT NULL, label TEXT DEFAULT '', summary TEXT DEFAULT '',
        centroid_vec TEXT, status TEXT DEFAULT 'active',
        member_count INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')),
        updated_at TEXT DEFAULT (datetime('now')), meta TEXT DEFAULT '{}',
        UNIQUE(user_id, agent_id, name)
    )""",
    """CREATE TABLE IF NOT EXISTS user_info (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, agent_id TEXT NOT NULL,
        attr_name TEXT NOT NULL, attr_value TEXT NOT NULL,
        value_type TEXT DEFAULT 'string', confidence REAL DEFAULT 1.0,
        is_static INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')),
        updated_at TEXT DEFAULT (datetime('now')), meta TEXT DEFAULT '{}',
        UNIQUE(user_id, agent_id, attr_name)
    )""",
    # Unified edge table (6 stable + auxiliary)
    """CREATE TABLE IF NOT EXISTS memory_edge (
        id TEXT PRIMARY KEY,
        rel_type TEXT NOT NULL,       -- MENTIONS|MEMBER_OF|ABOUT|PRECEDES|CAUSES|SUPERSEDES|HAS_CONTEXT|DEBATES
        src_type TEXT NOT NULL,       -- episode|memory_atom|entity|topic
        src_id TEXT NOT NULL,
        tgt_type TEXT NOT NULL,
        tgt_id TEXT NOT NULL,
        weight REAL DEFAULT 1.0, confidence REAL DEFAULT 1.0,
        evidence_text TEXT DEFAULT '', metadata TEXT DEFAULT '{}',
        status TEXT DEFAULT 'active',
        created_at TEXT DEFAULT (datetime('now')),
        UNIQUE(rel_type, src_type, src_id, tgt_type, tgt_id)
    )""",
    """CREATE TABLE IF NOT EXISTS memory_operation_log (
        id TEXT PRIMARY KEY, operation TEXT NOT NULL,
        target_id TEXT, reason TEXT DEFAULT '', confidence REAL DEFAULT 0.0,
        evidence_ids TEXT DEFAULT '[]', rule_triggered TEXT DEFAULT '',
        payload TEXT DEFAULT '{}', created_at TEXT DEFAULT (datetime('now'))
    )""",
    """CREATE TABLE IF NOT EXISTS session (
        id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
        user_id TEXT NOT NULL, agent_id TEXT NOT NULL,
        title TEXT DEFAULT '',
        started_at TEXT DEFAULT (datetime('now')),
        last_active TEXT DEFAULT (datetime('now')), meta TEXT DEFAULT '{}'
    )""",
]

# Indices
SQLITE_INDICES = [
    "CREATE INDEX IF NOT EXISTS idx_ep_user ON episode(user_id, agent_id)",
    "CREATE INDEX IF NOT EXISTS idx_atom_user ON memory_atom(user_id, agent_id)",
    "CREATE INDEX IF NOT EXISTS idx_atom_status ON memory_atom(status)",
    "CREATE INDEX IF NOT EXISTS idx_edge_src ON memory_edge(src_type, src_id, rel_type)",
    "CREATE INDEX IF NOT EXISTS idx_edge_tgt ON memory_edge(tgt_type, tgt_id, rel_type)",
    "CREATE INDEX IF NOT EXISTS idx_edge_type ON memory_edge(rel_type)",
]


class SQLiteGraphDB:
    """SQLite implementation matching the PostgreSQL GraphDB API.

    Uses synchronous SQLite with cosine similarity computed in Python.
    External API mirrors GraphDB.
    """

    def __init__(self, db_path: str | None = None) -> None:
        if db_path is None:
            db_path = str(
                os.path.join(
                    os.path.expanduser("~"), ".pcmg_lite", "graph_memory.db"
                )
            )
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._db_path = db_path
        self._conn: sqlite3.Connection | None = None
        self._lock = Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        for stmt in SQLITE_SCHEMA + SQLITE_INDICES:
            try:
                self._conn.execute(stmt)
            except Exception as e:
                logger.warning("Schema: %s", e)
        self._conn.commit()
        logger.info("SQLiteGraphDB connected to %s", self._db_path)

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *args):
        self.close()

    # ==================================================================
    # Episode
    # ==================================================================

    def upsert_episode(
        self, id: str, user_id: str, agent_id: str, session_id: str,
        content: str, title: str = "", summary: str = "",
        start_time: str | None = None, end_time: str | None = None,
        embedding: list | None = None, token_count: int = 0,
        processed: bool = False,
    ) -> None:
        emb = json.dumps(embedding) if embedding else None
        with self._lock:
            self._conn.execute(
                """INSERT OR REPLACE INTO episode
                   (id, user_id, agent_id, session_id, content, title,
                    summary, start_time, end_time, embedding, token_count, processed)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (id, user_id, agent_id, session_id, content, title,
                 summary, start_time, end_time, emb, token_count,
                 1 if processed else 0),
            )
            self._conn.commit()

    def get_episode(self, episode_id: str) -> dict | None:
        with self._lock:
            c = self._conn.execute("SELECT * FROM episode WHERE id=?", (episode_id,))
            row = c.fetchone()
            return _rowdict(c, row) if row else None

    def update_episode_meta(self, episode_id: str, title: str = "", summary: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE episode SET title=?, summary=? WHERE id=?",
                (title, summary, episode_id),
            )
            self._conn.commit()

    def mark_episode_processed(self, episode_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE episode SET processed=1 WHERE id=?", (episode_id,),
            )
            self._conn.commit()

    def get_unprocessed_episodes(self, limit: int = 10) -> list[dict]:
        with self._lock:
            c = self._conn.execute(
                "SELECT * FROM episode WHERE processed=0 ORDER BY created_at LIMIT ?",
                (limit,),
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    def get_episode_edges(self, episode_id: str) -> list[dict]:
        """Get all edges originating from an episode (CAUSES, PRECEDES, etc.).
        Used by search engine for causal chain traversal in WHY/WHEN queries.
        """
        return self.get_edges(src_type="episode", src_id=episode_id)

    def get_episode_atoms(self, episode_id: str, user_id: str, agent_id: str) -> list[dict]:
        """Get all active atoms belonging to a specific episode.
        Used by search engine to surface atoms from causally-linked episodes.
        """
        with self._lock:
            c = self._conn.execute(
                """SELECT * FROM memory_atom
                   WHERE episode_id=? AND user_id=? AND agent_id=? AND status='active'
                   ORDER BY importance DESC, confidence DESC""",
                (episode_id, user_id, agent_id),
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    # ==================================================================
    # MemoryAtom
    # ==================================================================

    def upsert_atom(
        self, id: str, user_id: str, agent_id: str,
        subject_id: str, subject_type: str, predicate: str,
        object_id: str | None = None, object_type: str = "literal",
        object_value: str | None = None, episode_id: str = "",
        evidence_spans: str = "[]", confidence: float = 0.5,
        importance: float = 0.5, version: int = 1,
        embedding: list | None = None,
        time_value: str | None = None,
        time_granularity: str | None = None,
        predicate_en: str | None = None,
    ) -> None:
        emb = json.dumps(embedding) if embedding else None
        with self._lock:
            self._conn.execute(
                """INSERT OR REPLACE INTO memory_atom
                   (id, user_id, agent_id, subject_id, subject_type,
                    predicate, predicate_en, object_id, object_type, object_value,
                    episode_id, evidence_spans, confidence, importance,
                    version, embedding, time_value, time_granularity, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'))""",
                (id, user_id, agent_id, subject_id, subject_type,
                 predicate, predicate_en, object_id, object_type, object_value,
                 episode_id, evidence_spans, confidence, importance,
                 version, emb, time_value, time_granularity),
            )
            self._conn.commit()

    def get_atom(self, atom_id: str) -> dict | None:
        with self._lock:
            c = self._conn.execute("SELECT * FROM memory_atom WHERE id=?", (atom_id,))
            row = c.fetchone()
            return _rowdict(c, row) if row else None

    def supersede_atom(self, old_id: str, new_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE memory_atom SET status='superseded', superseded_by=?, updated_at=datetime('now') WHERE id=?",
                (new_id, old_id),
            )
            self._conn.commit()

    def tombstone_atom(self, atom_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE memory_atom SET status='tombstoned', updated_at=datetime('now') WHERE id=?",
                (atom_id,),
            )
            self._conn.commit()

    def search_similar_atoms(
        self, embedding: list, user_id: str, agent_id: str, top_k: int = 20,
    ) -> list[dict]:
        with self._lock:
            c = self._conn.execute(
                "SELECT * FROM memory_atom WHERE user_id=? AND agent_id=? AND status='active' AND embedding IS NOT NULL",
                (user_id, agent_id),
            )
            rows = [_rowdict(c, r) for r in c.fetchall()]
        scored = []
        for r in rows:
            emb_str = r.get("embedding")
            if emb_str:
                try:
                    sim = _cosine(embedding, json.loads(emb_str))
                    r["_similarity"] = sim
                    scored.append(r)
                except Exception:
                    pass
        scored.sort(key=lambda x: x.get("_similarity", 0), reverse=True)
        return scored[:top_k]

    def search_atoms_by_text(
        self, query: str, user_id: str, agent_id: str, limit: int = 20,
    ) -> list[dict]:
        """Full-text match on predicate + object_value.

        Iteration-2 fix: split query into keywords and match ANY keyword
        (OR semantics). Previously used the whole query string as a single
        LIKE pattern, which failed for multi-word queries. Also searches
        entity names via a join, so entity-centric queries match.
        """
        import re as _re
        # Tokenize: keep CJK chars and alphanumeric runs (>=2 chars for latin)
        tokens = _re.findall(r'[\u4e00-\u9fff]+|[A-Za-z]{2,}|\d{2,}', query)
        # Filter generic stop tokens
        stop = {"的", "了", "是", "在", "和", "与", "或", "什么", "怎么", "如何",
                "哪些", "哪个", "为什么", "是否", "有没有", "the", "what", "when",
                "where", "who", "how", "did", "was", "were", "is", "are", "do",
                "does", "for", "and", "with", "about", "from", "that", "this",
                "they", "their", "her", "his", "she", "him", "you", "your"}
        tokens = [t for t in tokens if t.lower() not in stop and len(t) >= 1]
        if not tokens:
            # Fallback to whole-query LIKE
            tokens = [query]

        clauses = []
        params = [user_id, agent_id]
        for tok in tokens:
            pat = f"%{tok}%"
            # Match predicate (原文语言) OR predicate_en (英文翻译) OR object_value OR entity name
            clauses.append("(ma.predicate LIKE ? OR ma.predicate_en LIKE ? OR ma.object_value LIKE ? OR e.name LIKE ?)")
            params.extend([pat, pat, pat, pat])

        where_clause = " OR ".join(clauses)
        sql = f"""SELECT DISTINCT ma.*, COUNT(*) as _match_count
                  FROM memory_atom ma
                  LEFT JOIN entity e ON e.id = ma.subject_id AND e.user_id = ma.user_id
                  WHERE ma.user_id=? AND ma.agent_id=? AND ma.status='active'
                    AND ({where_clause})
                  GROUP BY ma.id
                  ORDER BY _match_count DESC, ma.importance DESC, ma.confidence DESC LIMIT ?"""
        params.append(limit)
        with self._lock:
            c = self._conn.execute(sql, params)
            return [_rowdict(c, r) for r in c.fetchall()]

    def get_atom_edges(self, atom_id: str) -> list[dict]:
        with self._lock:
            c = self._conn.execute(
                """SELECT * FROM memory_edge
                   WHERE status='active'
                     AND ((src_type='memory_atom' AND src_id=?)
                       OR (tgt_type='memory_atom' AND tgt_id=?))""",
                (atom_id, atom_id),
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    # ==================================================================
    # Entity
    # ==================================================================

    def upsert_entity(
        self, id: str, user_id: str, agent_id: str,
        entity_type: str, name: str, canonical_name: str = "",
        summary: str = "", aliases: list | None = None,
        embedding: list | None = None,
    ) -> None:
        emb = json.dumps(embedding) if embedding else None
        aliases_str = json.dumps(aliases or [])
        with self._lock:
            c = self._conn.execute(
                "SELECT id FROM entity WHERE user_id=? AND agent_id=? AND entity_type=? AND name=?",
                (user_id, agent_id, entity_type, name),
            )
            existing = c.fetchone()
            if existing:
                self._conn.execute(
                    "UPDATE entity SET canonical_name=COALESCE(NULLIF(?,''),canonical_name), summary=COALESCE(NULLIF(?,''),summary), updated_at=datetime('now') WHERE id=?",
                    (canonical_name, summary, existing[0]),
                )
            else:
                self._conn.execute(
                    """INSERT INTO entity
                       (id, user_id, agent_id, entity_type, name,
                        canonical_name, summary, aliases, embedding)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (id, user_id, agent_id, entity_type, name,
                     canonical_name or name, summary, aliases_str, emb),
                )
            self._conn.commit()

    def find_entity(self, name: str, user_id: str, agent_id: str) -> dict | None:
        with self._lock:
            c = self._conn.execute(
                """SELECT * FROM entity
                   WHERE user_id=? AND agent_id=?
                     AND (name=? OR aliases LIKE ?)
                   LIMIT 1""",
                (user_id, agent_id, name, f'%"{name}"%'),
            )
            row = c.fetchone()
            return _rowdict(c, row) if row else None

    def get_entities(self, user_id: str, agent_id: str) -> list[dict]:
        with self._lock:
            c = self._conn.execute(
                "SELECT * FROM entity WHERE user_id=? AND agent_id=? ORDER BY updated_at DESC",
                (user_id, agent_id),
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    def update_entity_aliases(self, entity_id: str, aliases: list) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE entity SET aliases=?, updated_at=datetime('now') WHERE id=?",
                (json.dumps(aliases), entity_id),
            )
            self._conn.commit()

    # ==================================================================
    # Topic
    # ==================================================================

    def upsert_topic(
        self, id: str, user_id: str, agent_id: str,
        name: str, label: str = "", summary: str = "",
        centroid_vec: list | None = None,
    ) -> None:
        emb = json.dumps(centroid_vec) if centroid_vec else None
        with self._lock:
            c = self._conn.execute(
                "SELECT id FROM topic WHERE user_id=? AND agent_id=? AND name=?",
                (user_id, agent_id, name),
            )
            existing = c.fetchone()
            if existing:
                if summary:
                    self._conn.execute(
                        "UPDATE topic SET summary=?, centroid_vec=COALESCE(?,centroid_vec), updated_at=datetime('now') WHERE id=?",
                        (summary, emb, existing[0]),
                    )
            else:
                self._conn.execute(
                    """INSERT INTO topic
                       (id, user_id, agent_id, name, label, summary, centroid_vec)
                       VALUES (?,?,?,?,?,?,?)""",
                    (id, user_id, agent_id, name, label, summary, emb),
                )
            self._conn.commit()

    def get_topics(self, user_id: str, agent_id: str) -> list[dict]:
        with self._lock:
            c = self._conn.execute(
                "SELECT * FROM topic WHERE user_id=? AND agent_id=? AND status='active' ORDER BY member_count DESC",
                (user_id, agent_id),
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    def search_topics_by_vector(
        self, embedding: list, user_id: str, agent_id: str, top_k: int = 5,
    ) -> list[dict]:
        with self._lock:
            c = self._conn.execute(
                "SELECT * FROM topic WHERE user_id=? AND agent_id=? AND status='active' AND centroid_vec IS NOT NULL",
                (user_id, agent_id),
            )
            rows = [_rowdict(c, r) for r in c.fetchall()]
        scored = []
        for r in rows:
            emb_str = r.get("centroid_vec")
            if emb_str:
                try:
                    sim = _cosine(embedding, json.loads(emb_str))
                    r["_similarity"] = sim
                    scored.append(r)
                except Exception:
                    pass
        scored.sort(key=lambda x: x.get("_similarity", 0), reverse=True)
        return scored[:top_k]

    def search_topics_by_text(
        self, text: str, user_id: str, agent_id: str,
    ) -> list[dict]:
        pattern = f"%{text}%"
        with self._lock:
            c = self._conn.execute(
                """SELECT * FROM topic
                   WHERE user_id=? AND agent_id=? AND status='active'
                     AND (name LIKE ? OR summary LIKE ?)
                   ORDER BY member_count DESC""",
                (user_id, agent_id, pattern, pattern),
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    def get_topic_entities(self, topic_id: str) -> list[dict]:
        with self._lock:
            c = self._conn.execute(
                """SELECT e.* FROM entity e
                   INNER JOIN memory_edge me
                     ON me.tgt_type='topic' AND me.tgt_id=?
                    AND me.src_type='entity' AND me.src_id=e.id
                    AND me.rel_type='MEMBER_OF' AND me.status='active'""",
                (topic_id,),
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    def get_topic_atoms(
        self, topic_ids: list[str], user_id: str, agent_id: str,
    ) -> list[dict]:
        placeholders = ",".join("?" * len(topic_ids))
        with self._lock:
            c = self._conn.execute(
                f"""SELECT DISTINCT ma.* FROM memory_atom ma
                   INNER JOIN memory_edge me
                     ON me.rel_type='MEMBER_OF' AND me.status='active'
                    AND me.src_type='memory_atom' AND me.src_id=ma.id
                    AND me.tgt_type='topic' AND me.tgt_id IN ({placeholders})
                   WHERE ma.user_id=? AND ma.agent_id=? AND ma.status='active'
                   ORDER BY ma.importance DESC""",
                topic_ids + [user_id, agent_id],
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    def get_entity_atoms(
        self, entity_ids: list[str], user_id: str, agent_id: str,
    ) -> list[dict]:
        if not entity_ids:
            return []
        placeholders = ",".join("?" * len(entity_ids))
        with self._lock:
            c = self._conn.execute(
                f"""SELECT DISTINCT ma.* FROM memory_atom ma
                   INNER JOIN memory_edge me
                     ON me.status='active'
                    AND ((me.rel_type='ABOUT' AND me.tgt_type='entity' AND me.tgt_id IN ({placeholders}) AND me.src_type='memory_atom' AND me.src_id=ma.id)
                      OR (me.rel_type='MENTIONS' AND me.tgt_type='entity' AND me.tgt_id IN ({placeholders}) AND me.src_type='episode' AND me.src_id=ma.episode_id))
                   WHERE ma.user_id=? AND ma.agent_id=? AND ma.status='active'
                   ORDER BY ma.importance DESC""",
                entity_ids + entity_ids + [user_id, agent_id],
            )
            return [_rowdict(c, r) for r in c.fetchall()]

    # ==================================================================
    # Memory Edge (unified table)
    # ==================================================================

    def create_edge(
        self, rel_type: str, src_type: str, src_id: str,
        tgt_type: str, tgt_id: str, weight: float = 1.0,
        confidence: float = 1.0, evidence_text: str = "",
        metadata: dict | None = None,
    ) -> str:
        edge_id = f"edg_{uuid.uuid4().hex[:12]}"
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """INSERT OR REPLACE INTO memory_edge
                   (id, rel_type, src_type, src_id, tgt_type, tgt_id,
                    weight, confidence, evidence_text, metadata, status)
                   VALUES (?,?,?,?,?,?,?,?,?,?,'active')""",
                (edge_id, rel_type, src_type, src_id, tgt_type, tgt_id,
                 weight, confidence, evidence_text, meta_str),
            )
            self._conn.commit()
        return edge_id

    def get_edges(
        self, src_type: str | None = None, src_id: str | None = None,
        tgt_type: str | None = None, tgt_id: str | None = None,
        rel_type: str | None = None,
    ) -> list[dict]:
        clauses = ["status='active'"]
        params = []
        for field, val in [("src_type", src_type), ("src_id", src_id),
                           ("tgt_type", tgt_type), ("tgt_id", tgt_id),
                           ("rel_type", rel_type)]:
            if val is not None:
                clauses.append(f"{field}=?")
                params.append(val)
        query = f"SELECT * FROM memory_edge WHERE {' AND '.join(clauses)}"
        with self._lock:
            c = self._conn.execute(query, params)
            return [_rowdict(c, r) for r in c.fetchall()]

    # ==================================================================
    # Operation Log
    # ==================================================================

    def log_operation(
        self, id: str, operation: str, target_id: str | None = None,
        reason: str = "", confidence: float = 0.0,
        evidence_ids: list | None = None, rule_triggered: str = "",
        payload: dict | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT OR REPLACE INTO memory_operation_log
                   (id, operation, target_id, reason, confidence,
                    evidence_ids, rule_triggered, payload)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (id, operation, target_id, reason, confidence,
                 json.dumps(evidence_ids or []), rule_triggered,
                 json.dumps(payload or {}, ensure_ascii=False)),
            )
            self._conn.commit()

    # ==================================================================
    # UserInfo
    # ==================================================================

    def upsert_user_info(
        self, id: str, user_id: str, agent_id: str,
        attr_name: str, attr_value: str, value_type: str = "string",
        confidence: float = 1.0, is_static: bool = False,
    ) -> None:
        with self._lock:
            c = self._conn.execute(
                "SELECT id FROM user_info WHERE user_id=? AND agent_id=? AND attr_name=?",
                (user_id, agent_id, attr_name),
            )
            existing = c.fetchone()
            if existing:
                self._conn.execute(
                    "UPDATE user_info SET attr_value=?, confidence=?, updated_at=datetime('now') WHERE id=?",
                    (attr_value, confidence, existing[0]),
                )
            else:
                self._conn.execute(
                    """INSERT INTO user_info
                       (id, user_id, agent_id, attr_name, attr_value,
                        value_type, confidence, is_static)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (id, user_id, agent_id, attr_name, attr_value,
                     value_type, confidence, 1 if is_static else 0),
                )
            self._conn.commit()


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _rowdict(cursor: sqlite3.Cursor, row: tuple | None) -> dict:
    if row is None:
        return {}
    cols = [desc[0] for desc in cursor.description]
    return dict(zip(cols, row))
