# -*- coding: utf-8 -*-
"""PCMG-Lite: Knowledge Graph Long-Term Memory for QwenPaw.

Module exports:
  - GraphMemoryConfig   — scene-agnostic configuration
  - GraphDB             — PostgreSQL + pgvector async client
  - SQLiteGraphDB       — SQLite dev/test adapter (same API)
  - MemoryPipeline      — fast path + slow path + boundary detection
  - Adjudicator         — LLM-first 4-operation memory judge
  - SearchEngine        — topic-first multi-stage retrieval
  - prompts             — scene-agnostic LLM prompts
  - schema              — 11-table PostgreSQL DDL
"""

from .config import GraphMemoryConfig
from .db import GraphDB
from .sqlite_db import SQLiteGraphDB
from .pipeline import MemoryPipeline
from .adjudicator import Adjudicator, AdjudicatorConfig
from .search_engine import SearchEngine
from . import prompts
from . import schema

__all__ = [
    "GraphMemoryConfig",
    "GraphDB",
    "SQLiteGraphDB",
    "MemoryPipeline",
    "Adjudicator",
    "AdjudicatorConfig",
    "SearchEngine",
    "prompts",
    "schema",
]
