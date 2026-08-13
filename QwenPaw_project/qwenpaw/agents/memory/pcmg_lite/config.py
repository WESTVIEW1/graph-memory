# -*- coding: utf-8 -*-
"""PCMG-Lite configuration models — scene-agnostic."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class GraphMemoryConfig:
    """Configuration for PCMG-Lite Graph-Based Memory Manager.

    Postgres (production):
        pg_host, pg_port, pg_database, pg_user, pg_password

    SQLite (development):
        sqlite_db_path — if set, SQLite is used instead of PostgreSQL

    LLM:
        llm_model, llm_api_key, llm_base_url, llm_temperature

    Search:
        max_beam_width, beam_decay_rate, max_hops, rrf_k, search_top_k

    Pipeline:
        min_atom_confidence, slow_path_batch_size,
        fast_path_batch_size (messages before boundary check),
        boundary_timeout_minutes (force-split after N min gap),
        boundary_max_messages (force-split after N messages),
        max_active_topics (per-user cap on topics)

    Adjudicator:
        adjudicator_min_confidence_add, adjudicator_candidate_top_k

    Feature:
        enabled
    """

    # ------ Database ------
    pg_host: str = "localhost"
    pg_port: int = 5432
    pg_database: str = "pcmg_memory"
    pg_user: str = "postgres"
    pg_password: str = ""
    pg_pool_min: int = 2
    pg_pool_max: int = 10

    sqlite_db_path: str = ""

    # ------ Vector ------
    embedding_dim: int = 768
    vector_table: str = "episode_embeddings"

    # ------ Embedding provider ------
    # Strategy: "hash" (fallback), "openai_compat" (OpenAI-compatible embedding API)
    embedding_strategy: str = "hash"
    embedding_api_key: str = ""           # API key for embedding provider
    embedding_base_url: str = ""          # e.g. "https://api.siliconflow.cn/v1"
    embedding_model: str = ""             # e.g. "BAAI/bge-m3"

    # ------ LLM ------
    llm_model: str = "deepseek-chat"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_temperature: float = 0.1
    llm_max_tokens: int = 4096

    # ------ Search ------
    max_beam_width: int = 8
    beam_decay_rate: float = 0.7
    max_hops: int = 4
    rrf_k: int = 60
    search_top_k: int = 20
    search_topic_match_top_k: int = 5

    # ------ Pipeline: Episode boundary detection ------
    fast_path_batch_size: int = 5
    boundary_timeout_minutes: int = 30
    boundary_max_messages: int = 20
    boundary_llm_enabled: bool = True

    # ------ Pipeline: Slow path ------
    min_atom_confidence: float = 0.6
    slow_path_batch_size: int = 10
    max_active_topics: int = 30

    # ------ Adjudicator (LLM-first) ------
    adjudicator_min_confidence_add: float = 0.3
    adjudicator_candidate_top_k: int = 5
    adjudicator_exact_dedup: bool = True
    adjudicator_delete_pattern_match: bool = True

    # ------ Feature ------
    enabled: bool = True
    debug_mode: bool = False
