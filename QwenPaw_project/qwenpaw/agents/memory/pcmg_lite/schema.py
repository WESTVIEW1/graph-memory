# -*- coding: utf-8 -*-
"""PCMG-Lite PostgreSQL schema — aligned with the 6 relation types from the plan.

PostgreSQL DDL for: Evidence, Episode, MemoryAtom, Entity, Topic,
UserInfo, and a unified memory_edge table for all 6 stable relations plus
auxiliary edges.
"""

# ---------------------------------------------------------------------------
# 1. Core objects (5 types)
# ---------------------------------------------------------------------------

EVIDENCE_TABLE = """
CREATE TABLE IF NOT EXISTS evidence (
    id              TEXT PRIMARY KEY,
    source_uri      TEXT NOT NULL,
    biz_key         TEXT,                  -- 业务幂等键
    content_version TEXT DEFAULT '1.0',
    event_time      TIMESTAMPTZ,
    checksum        TEXT NOT NULL,
    acl             TEXT DEFAULT '{}',
    meta            JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT now(),
    deleted_at      TIMESTAMPTZ,           -- 标记不可变删除
    UNIQUE (source_uri, checksum)
);
"""

EPISODE_TABLE = """
CREATE TABLE IF NOT EXISTS episode (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    session_id      TEXT DEFAULT '',
    run_id          TEXT DEFAULT '',
    content         TEXT NOT NULL,          -- 原始对话文本
    title           TEXT DEFAULT '',        -- 简短标题
    summary         TEXT DEFAULT '',        -- 事件摘要
    start_time      TIMESTAMPTZ,            -- Episode 起始时间
    end_time        TIMESTAMPTZ,            -- Episode 结束时间
    embedding       vector(1536),
    token_count     INTEGER DEFAULT 0,
    processed       BOOLEAN DEFAULT false,
    created_at      TIMESTAMPTZ DEFAULT now(),
    meta            JSONB DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_episode_user ON episode(user_id, agent_id);
CREATE INDEX IF NOT EXISTS idx_episode_time  ON episode(start_time);
"""

MEMORY_ATOM_TABLE = """
CREATE TABLE IF NOT EXISTS memory_atom (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    -- 三元组字段
    subject_id      TEXT NOT NULL,          -- Entity.id 或 UserInfo.id
    subject_type    TEXT NOT NULL,          -- 'entity' | 'user_info'
    predicate       TEXT NOT NULL,          -- 自然语言谓词
    object_id       TEXT,                   -- Entity.id（宾语为实体时）
    object_type     TEXT,                   -- 'entity' | 'literal' | 'boolean'
    object_value    TEXT,                   -- 字面量值
    -- 源与证据
    episode_id      TEXT NOT NULL REFERENCES episode(id) ON DELETE CASCADE,
    evidence_spans  TEXT DEFAULT '[]',      -- JSON: ["span1","span2"]
    confidence      REAL DEFAULT 0.5,
    evidence_quality REAL DEFAULT 0.5,
    -- 时间有效性
    valid_from      TIMESTAMPTZ,
    valid_until     TIMESTAMPTZ,
    -- 版本管理
    status          TEXT DEFAULT 'active',   -- active|superseded|tombstoned|review
    version         INTEGER DEFAULT 1,
    superseded_by   TEXT,                   -- 指向新版本
    -- 记忆衰减
    importance      REAL DEFAULT 0.5,
    last_confirmed  TIMESTAMPTZ DEFAULT now(),
    -- 索引
    embedding       vector(1536),
    created_at      TIMESTAMPTZ DEFAULT now(),
    updated_at      TIMESTAMPTZ DEFAULT now(),
    meta            JSONB DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_atom_user   ON memory_atom(user_id, agent_id);
CREATE INDEX IF NOT EXISTS idx_atom_subj   ON memory_atom(subject_id, predicate);
CREATE INDEX IF NOT EXISTS idx_atom_status ON memory_atom(status);
CREATE INDEX IF NOT EXISTS idx_atom_emb    ON memory_atom
    USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL;
"""

ENTITY_TABLE = """
CREATE TABLE IF NOT EXISTS entity (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    entity_type     TEXT NOT NULL,           -- 动态类型，LLM 自由生成
    name            TEXT NOT NULL,
    canonical_name  TEXT DEFAULT '',
    summary         TEXT DEFAULT '',
    aliases         TEXT[] DEFAULT '{}',
    external_key    TEXT,                    -- 外部主键，优先匹配
    embedding       vector(1536),
    created_at      TIMESTAMPTZ DEFAULT now(),
    updated_at      TIMESTAMPTZ DEFAULT now(),
    meta            JSONB DEFAULT '{}',
    UNIQUE (user_id, agent_id, entity_type, name)
);
CREATE INDEX IF NOT EXISTS idx_entity_emb ON entity
    USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL;
"""

TOPIC_TABLE = """
CREATE TABLE IF NOT EXISTS topic (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    name            TEXT NOT NULL,
    label           TEXT DEFAULT '',
    summary         TEXT DEFAULT '',
    centroid_vec    vector(1536),
    status          TEXT DEFAULT 'active',   -- active|archived
    member_count    INTEGER DEFAULT 0,
    created_at      TIMESTAMPTZ DEFAULT now(),
    updated_at      TIMESTAMPTZ DEFAULT now(),
    meta            JSONB DEFAULT '{}',
    UNIQUE (user_id, agent_id, name)
);
CREATE INDEX IF NOT EXISTS idx_topic_emb ON topic
    USING hnsw (centroid_vec vector_cosine_ops) WHERE centroid_vec IS NOT NULL;
"""

USER_INFO_TABLE = """
CREATE TABLE IF NOT EXISTS user_info (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    attr_name       TEXT NOT NULL,
    attr_value      TEXT NOT NULL,
    value_type      TEXT DEFAULT 'string',
    confidence      REAL DEFAULT 1.0,
    is_static       BOOLEAN DEFAULT false,
    created_at      TIMESTAMPTZ DEFAULT now(),
    updated_at      TIMESTAMPTZ DEFAULT now(),
    meta            JSONB DEFAULT '{}',
    UNIQUE (user_id, agent_id, attr_name)
);
"""

# ---------------------------------------------------------------------------
# 2. Unified relationship edge table (6 stable types)
# ---------------------------------------------------------------------------

MEMORY_EDGE_TABLE = """
CREATE TABLE IF NOT EXISTS memory_edge (
    id              TEXT PRIMARY KEY,
    -- 关系类型：MENTIONS|MEMBER_OF|ABOUT|PRECEDES|CAUSES|SUPERSEDES|
    --           （保留HAS_CONTEXT与DEBATES作为辅助类型）
    rel_type        TEXT NOT NULL,
    -- 源端
    src_type        TEXT NOT NULL,  -- episode|memory_atom|entity|topic
    src_id          TEXT NOT NULL,
    -- 目标端
    tgt_type        TEXT NOT NULL,
    tgt_id          TEXT NOT NULL,
    -- 属性
    weight          REAL DEFAULT 1.0,
    confidence      REAL DEFAULT 1.0,
    evidence_text   TEXT DEFAULT '',
    metadata        JSONB DEFAULT '{}',
    -- 状态
    status          TEXT DEFAULT 'active',
    created_at      TIMESTAMPTZ DEFAULT now(),
    UNIQUE (rel_type, src_type, src_id, tgt_type, tgt_id)
);
CREATE INDEX IF NOT EXISTS idx_edge_src    ON memory_edge(src_type, src_id, rel_type);
CREATE INDEX IF NOT EXISTS idx_edge_tgt    ON memory_edge(tgt_type, tgt_id, rel_type);
CREATE INDEX IF NOT EXISTS idx_edge_type   ON memory_edge(rel_type);
CREATE INDEX IF NOT EXISTS idx_edge_status ON memory_edge(status);
"""

# ---------------------------------------------------------------------------
# 3. Auxiliary tables
# ---------------------------------------------------------------------------

SESSION_TABLE = """
CREATE TABLE IF NOT EXISTS session (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    user_id         TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    title           TEXT DEFAULT '',
    started_at      TIMESTAMPTZ DEFAULT now(),
    last_active     TIMESTAMPTZ DEFAULT now(),
    meta            JSONB DEFAULT '{}'
);
"""

OPERATION_LOG_TABLE = """
CREATE TABLE IF NOT EXISTS memory_operation_log (
    id              TEXT PRIMARY KEY,
    operation       TEXT NOT NULL,          -- ADD|UPDATE|DELETE|NOOP
    target_id       TEXT,
    reason          TEXT DEFAULT '',
    confidence      REAL DEFAULT 0.0,
    evidence_ids    TEXT[] DEFAULT '{}',
    rule_triggered  TEXT DEFAULT '',        -- 规则名或 'llm'
    payload         JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT now()
);
"""

CATEGORY_TABLE = """
CREATE TABLE IF NOT EXISTS category_projection (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    layer           INTEGER NOT NULL,       -- 1 或 2
    name            TEXT NOT NULL,
    parent_id       TEXT,                   -- 上层 Category
    member_count    INTEGER DEFAULT 0,
    created_at      TIMESTAMPTZ DEFAULT now(),
    UNIQUE (user_id, agent_id, layer, name)
);
"""

CATEGORY_MEMBER_TABLE = """
CREATE TABLE IF NOT EXISTS category_member (
    category_id     TEXT NOT NULL REFERENCES category_projection(id),
    member_type     TEXT NOT NULL,          -- entity|topic
    member_id       TEXT NOT NULL,
    PRIMARY KEY (category_id, member_type, member_id)
);
"""

# ---------------------------------------------------------------------------
# 4. Collect all statements
# ---------------------------------------------------------------------------

ALL_SCHEMA_STATEMENTS = [
    EVIDENCE_TABLE,
    EPISODE_TABLE,
    MEMORY_ATOM_TABLE,
    ENTITY_TABLE,
    TOPIC_TABLE,
    USER_INFO_TABLE,
    MEMORY_EDGE_TABLE,
    SESSION_TABLE,
    OPERATION_LOG_TABLE,
    CATEGORY_TABLE,
    CATEGORY_MEMBER_TABLE,
]

# -- Relation type semantics (docstring reference) --
# MENTIONS:   Episode → Entity    (抽取 + 实体消歧)      稳定保留
# MEMBER_OF:  Episode/Atom → Topic (主题归属)             可重建
# ABOUT:      Topic/Atom → Entity  (抽取)                 稳定保留
# PRECEDES:   Episode → Episode    (同主体相邻事件)       仅保留局部链
# CAUSES:     Atom/Ep → Atom/Ep    (显式/高置信推断)      带modality
# SUPERSEDES: Atom → Atom          (UPDATE操作)           永久审计
# -- Auxiliary --
# HAS_CONTEXT: Atom → Episode      (溯源)
# DEBATES:     Atom ↔ Atom         (矛盾记录)
