# -*- coding: utf-8 -*-
"""PCMG-Lite Graph Memory Manager for QwenPaw.

Implements the BaseMemoryManager interface backed by a knowledge graph
(PostgreSQL + pgvector or SQLite for dev/test).

Key improvements:
  - Topic-first retrieval: match topics → entities → atoms
  - Scene-agnostic prompts: no hardcoded banking entity types
  - LLM-first adjudication with rule-based safety net
  - Episode boundary detection for meaningful segmentation
  - 6 stable relation types aligned with the plan
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agentscope.message import Msg, TextBlock
from agentscope.message import ToolResultState
from agentscope.tool import ToolChunk

from .base_memory_manager import BaseMemoryManager, memory_registry
from ...config.config import load_agent_config
from ...exceptions import ConfigurationException as ConfigurationError

from .pcmg_lite.config import GraphMemoryConfig
from .pcmg_lite.pipeline import MemoryPipeline
from .pcmg_lite.search_engine import SearchEngine
from .pcmg_lite.adjudicator import Adjudicator, AdjudicatorConfig
from .pcmg_lite.prompts import SYSTEM_GUIDANCE_ZH

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# LLM & Embedding Helpers
# ---------------------------------------------------------------------------

def _make_deepseek_llm_call(
    api_key: str,
    model: str = "deepseek-chat",
    base_url: str = "https://api.deepseek.com/v1",
    temperature: float = 0.1,
    max_tokens: int = 2048,
) -> Any:
    """Create an async LLM call function using DeepSeek API.

    Returns an async function that takes a **single prompt string** and returns
    the model's response text.
    """
    import aiohttp

    async def llm_call(prompt: str) -> str:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": ""},
                {"role": "user", "content": prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=90),
            ) as resp:
                data = await resp.json()
                if "choices" in data:
                    return data["choices"][0]["message"]["content"]
                error_msg = data.get("error", {}).get("message", str(data))
                raise RuntimeError(f"LLM API error: {error_msg}")
    return llm_call


def _make_hash_embedding_fn(dim: int = 768) -> Any:
    """Deterministic hash-based embedding fallback."""
    import numpy as np

    async def embedding_fn(text: str) -> list[float]:
        vec = np.zeros(dim)
        for i in range(dim):
            h = hashlib.sha256(f"{text}:{i}:{dim}".encode()).digest()
            vec[i] = (int.from_bytes(h[:4], 'big') / (2**32)) * 2 - 1
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec.tolist()

    return embedding_fn


def _make_openai_compat_embedding_fn(
    api_key: str,
    base_url: str,
    model: str,
    dim: int = 1024,
) -> Any:
    """OpenAI-compatible embedding API (e.g. SiliconFlow / BGE-M3 / OpenAI).

    Calls POST {base_url}/embeddings with {"model": ..., "input": ...}.
    Returns an async function that takes text and returns a list[float].
    """
    import aiohttp

    async def embedding_fn(text: str) -> list[float]:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "input": text,
        }
        url = f"{base_url.rstrip('/')}/embeddings"
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url,
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                data = await resp.json()
                if "data" in data and len(data["data"]) > 0:
                    return data["data"][0]["embedding"]
                raise RuntimeError(f"Embedding API error: {data}")
    return embedding_fn


# ---------------------------------------------------------------------------
# GraphMemoryManager
# ---------------------------------------------------------------------------


@memory_registry.register("pcmg_graph")
class GraphMemoryManager(BaseMemoryManager):
    """Knowledge-graph-based long-term memory manager.

    Architecture (revised):
      1. Fast Path: Messages → Episode (with boundary detection)
      2. Slow Path: Episode → Entities + MemoryAtoms → Adjudicate → Persist → Link Topics
      3. Search: Topic-first → Entity expansion → RRF anchors → Beam search → Path decay

    Configuration fields (in agent YAML / memory_config):
      ```
      memory_config:
        memory_manager: pcmg_graph
        pg_host: "localhost"
        pg_port: 5432
        pg_database: "pcmg_memory"
        pg_user: "postgres"
        pg_password: ""
        sqlite_db_path: ""              # if set, uses SQLite instead of PG
        llm_model: "deepseek-chat"
        llm_api_key: "sk-xxx"
        llm_base_url: "https://api.deepseek.com/v1"
        embedding_dim: 768
        max_beam_width: 8
        beam_decay_rate: 0.7
        max_hops: 4
        fast_path_batch_size: 5
        boundary_timeout_minutes: 30
        boundary_max_messages: 20
        enabled: true
      ```
    """

    def __init__(self, working_dir: str, agent_id: str) -> None:
        super().__init__(working_dir=working_dir, agent_id=agent_id)
        self._config: GraphMemoryConfig | None = None
        self._db: Any = None            # GraphDB or SQLiteGraphDB
        self._pipeline: MemoryPipeline | None = None
        self._search_engine: SearchEngine | None = None
        self._adjudicator: Adjudicator = Adjudicator()
        self._llm_call: Any = None
        self._embedding_fn: Any = None
        self._persisted_msg_ids: set[str] = set()
        self._pending_add_tasks: set[asyncio.Task[None]] = set()
        self._effective_user_id: str = "shared"
        self._effective_agent_id: str = "shared"
        self._slow_path_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------
    # Lifecycle (Abstract methods)
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Initialize GraphMemoryManager from agent config."""
        agent_config = load_agent_config(self.agent_id)
        raw_cfg = getattr(agent_config.running, "graph_memory_config", None) or \
                  getattr(agent_config.running, "memory_config", {})

        if not raw_cfg:
            logger.warning(
                "No memory_config for agent '%s'. Graph memory DISABLED.",
                self.agent_id,
            )
            self._config = None
            return

        # Build config
        cfg_dict = {}
        for attr in [
            "pg_host", "pg_port", "pg_database", "pg_user", "pg_password",
            "pg_pool_min", "pg_pool_max", "sqlite_db_path",
            "embedding_dim", "vector_table",
            "embedding_strategy", "embedding_api_key",
            "embedding_base_url", "embedding_model",
            "llm_model", "llm_api_key", "llm_base_url", "llm_temperature",
            "llm_max_tokens",
            "max_beam_width", "beam_decay_rate", "max_hops", "rrf_k",
            "search_top_k", "search_topic_match_top_k",
            "fast_path_batch_size", "boundary_timeout_minutes",
            "boundary_max_messages", "boundary_llm_enabled",
            "min_atom_confidence", "slow_path_batch_size",
            "max_active_topics",
            "adjudicator_min_confidence_add", "adjudicator_candidate_top_k",
            "adjudicator_exact_dedup", "adjudicator_delete_pattern_match",
            "enabled", "debug_mode",
        ]:
            if isinstance(raw_cfg, dict):
                val = raw_cfg.get(attr)
            else:
                val = getattr(raw_cfg, attr, None)
            if val is not None:
                cfg_dict[attr] = val

        self._config = GraphMemoryConfig(**cfg_dict)

        if not self._config.enabled:
            logger.info("Graph memory disabled for agent '%s'.", self.agent_id)
            self._config = None
            return

        # Resolve identity
        self._effective_agent_id = self.agent_id

        # Setup LLM
        api_key = self._config.llm_api_key
        if not api_key:
            # Try reading from the DS_api_key.txt file in workspace
            key_file = os.path.join(
                os.path.dirname(self.working_dir), "..", "..", "..", "DS_api_key.txt"
            )
            try:
                with open(key_file, "r") as f:
                    api_key = f.read().strip()
                self._config.llm_api_key = api_key
            except Exception:
                pass

        if not api_key:
            logger.warning("No llm_api_key configured. LLM features disabled.")
        else:
            self._llm_call = _make_deepseek_llm_call(
                api_key=api_key,
                model=self._config.llm_model,
                base_url=self._config.llm_base_url,
                temperature=self._config.llm_temperature,
                max_tokens=self._config.llm_max_tokens,
            )

            # ---- Embedding provider selection ----
            emb_strategy = (self._config.embedding_strategy or "hash").lower()
            if emb_strategy == "openai_compat" and self._config.embedding_api_key:
                try:
                    self._embedding_fn = _make_openai_compat_embedding_fn(
                        api_key=self._config.embedding_api_key,
                        base_url=self._config.embedding_base_url,
                        model=self._config.embedding_model,
                        dim=self._config.embedding_dim,
                    )
                    logger.info(
                        "Embedding: openai_compat (model=%s, url=%s)",
                        self._config.embedding_model,
                        self._config.embedding_base_url,
                    )
                except Exception as e:
                    logger.warning(
                        "openai_compat embedding init failed: %s. "
                        "Falling back to hash.", e,
                    )
                    self._embedding_fn = _make_hash_embedding_fn(
                        dim=self._config.embedding_dim,
                    )
            else:
                self._embedding_fn = _make_hash_embedding_fn(
                    dim=self._config.embedding_dim,
                )
                logger.info(
                    "Embedding: hash (dim=%d). Configure embedding_strategy="
                    "'openai_compat' for real semantic vectors.",
                    self._config.embedding_dim,
                )

        # Connect database
        sqlite_path = self._config.sqlite_db_path
        use_sqlite = bool(sqlite_path)

        if use_sqlite:
            from .pcmg_lite.sqlite_db import SQLiteGraphDB
            self._db = SQLiteGraphDB(db_path=sqlite_path)
            self._db.connect()
            logger.info("Using SQLiteGraphDB at %s", sqlite_path)
        else:
            try:
                from .pcmg_lite.db import GraphDB
                self._db = GraphDB(
                    host=self._config.pg_host,
                    port=self._config.pg_port,
                    database=self._config.pg_database,
                    user=self._config.pg_user,
                    password=self._config.pg_password,
                    vector_dim=self._config.embedding_dim,
                    pool_min=self._config.pg_pool_min,
                    pool_max=self._config.pg_pool_max,
                )
                await self._db.connect()
            except Exception as e:
                logger.warning(
                    "PostgreSQL unavailable: %s. Falling back to SQLite.", e
                )
                from .pcmg_lite.sqlite_db import SQLiteGraphDB
                self._db = SQLiteGraphDB()
                self._db.connect()

        # Configure adjudicator (LLM-first)
        adj_config = AdjudicatorConfig(
            exact_hash_match=self._config.adjudicator_exact_dedup,
            confidence_threshold_delete=0.6,
            min_confidence_add=self._config.adjudicator_min_confidence_add,
            candidate_top_k=self._config.adjudicator_candidate_top_k,
        )
        self._adjudicator = Adjudicator(config=adj_config)

        # Initialize pipeline
        self._pipeline = MemoryPipeline(
            db=self._db,
            adjudicator=self._adjudicator,
            embed_fn=self._embedding_fn,
            llm_call=self._llm_call,
            fast_path_batch_size=self._config.fast_path_batch_size,
            boundary_timeout_minutes=self._config.boundary_timeout_minutes,
            boundary_max_messages=self._config.boundary_max_messages,
        )

        # Initialize search engine
        self._search_engine = SearchEngine(
            db=self._db,
            embed_fn=self._embedding_fn,
            llm_call=self._llm_call,
            beam_width=self._config.max_beam_width,
            max_hops=self._config.max_hops,
            top_k=self._config.search_top_k,
            rrf_k=self._config.rrf_k,
        )

        logger.info("GraphMemoryManager started for agent '%s'", self.agent_id)

    async def close(self) -> bool:
        """Clean up resources."""
        if self._slow_path_task and not self._slow_path_task.done():
            self._slow_path_task.cancel()
            try:
                await self._slow_path_task
            except asyncio.CancelledError:
                pass
        self._slow_path_task = None

        if self._pending_add_tasks:
            await asyncio.gather(
                *list(self._pending_add_tasks), return_exceptions=True,
            )
            self._pending_add_tasks.clear()

        db = self._db
        self._db = None
        if db:
            try:
                if hasattr(db, "close"):
                    result = db.close()
                    if asyncio.iscoroutine(result):
                        await result
                return True
            except Exception:
                logger.exception("DB close failed")
                return False
        return True

    def get_memory_config(self) -> Any:
        return self._config

    def get_memory_prompt(self) -> str:
        agent_config = load_agent_config(self.agent_id)
        language = getattr(agent_config, "language", "zh") or "zh"
        return SYSTEM_GUIDANCE_ZH if language == "zh" else ""

    def list_memory_tools(self) -> list[Callable[..., ToolChunk]]:
        return [self.memory_search]

    def get_auto_memory_interval(self) -> int:
        return 1

    # ------------------------------------------------------------------
    # Memory Search (Tool)
    # ------------------------------------------------------------------

    async def memory_search(
        self, query: str, max_results: int = 5, min_score: float = 0.1,
    ) -> ToolChunk:
        """Search graph-backed memories with topic-first retrieval."""
        if self._config is None or self._db is None or self._search_engine is None:
            return _empty_tool_chunk()

        try:
            result = await self._search_engine.search(
                query=query,
                user_id=self._effective_user_id,
                agent_id=self._effective_agent_id,
            )

            # Format results
            parts: list[str] = []
            matched_topics = result.get("matched_topics", [])

            if matched_topics:
                topic_names = [t.get("name", t.get("id", "?")) for t in matched_topics[:3]]
                parts.append(f"[匹配主题] {', '.join(topic_names)}")

            # Answer from synthesis (if LLM available)
            answer = result.get("answer", "")
            if answer:
                parts.append(f"[回答] {answer}")

            # Raw results
            for item in result.get("results", [])[:max_results]:
                score = item.get("_final_score", item.get("_rrf_score", 0))
                if score < min_score:
                    continue
                pred = item.get("predicate", "")
                obj = item.get("object_value", "") or item.get("object_id", "")
                conf = item.get("confidence", 0)
                parts.append(
                    f"[score={score:.2f}, conf={conf:.2f}] {pred} → {obj}"
                )

            if not parts or (len(parts) == 1 and "匹配主题" in parts[0] and not answer):
                return _empty_tool_chunk()

            return ToolChunk(
                is_last=True,
                state=ToolResultState.SUCCESS,
                content=[TextBlock(type="text", text="\n".join(parts))],
            )
        except Exception as e:
            logger.warning("Graph search failed: %s", e)
            return _empty_tool_chunk()

    # ------------------------------------------------------------------
    # Auto Memory (Periodic Persistence)
    # ------------------------------------------------------------------

    async def auto_memory(self, all_messages: list[Msg], **kwargs) -> None:
        """Automatically persist user messages to graph memory.

        Fast path: accumulate messages, detect episode boundaries, persist.
        Slow path: triggered asynchronously for atom extraction.
        """
        if self._config is None or self._db is None or self._pipeline is None:
            return

        all_messages = self._messages_without_auto_memory_search(all_messages)

        new_messages = [
            msg for msg in all_messages
            if msg.role in ("user", "assistant") and msg.id not in self._persisted_msg_ids
        ]
        if not new_messages:
            return

        # Convert to dict format for pipeline
        batch = []
        for msg in new_messages:
            text = (
                msg.get_text_content()
                if hasattr(msg, "get_text_content")
                else str(msg.content)
            )
            if not text.strip():
                continue
            batch.append({
                "role": msg.role,
                "content": text,
                "timestamp": getattr(msg, "timestamp", None),
            })
            self._persisted_msg_ids.add(msg.id)

        if batch:
            # Fast path: accumulate + boundary detection
            self._schedule_fast_path(batch)

        # Trigger slow path asynchronously
        if self._slow_path_task is None or self._slow_path_task.done():
            self._slow_path_task = asyncio.create_task(self._run_slow_path())

    async def auto_memory_search(
        self, messages: list[Msg] | Msg, agent_name: str = "", **kwargs: Any,
    ) -> dict | None:
        """Auto-search before model call."""
        del agent_name, kwargs
        if self._config is None:
            return None
        msgs = [messages] if isinstance(messages, Msg) else list(messages)
        query = self._build_query(msgs)
        if not query:
            return None
        result = await self.memory_search(query=query, max_results=5)
        text = self._tool_chunk_text(result).strip()
        if not text or text == "No relevant memories found.":
            return None
        assistant_msg = self._build_auto_memory_search_msg(
            query=query, max_results=5, text=text,
        )
        return {"query": query, "text": text, "msg": msgs + [assistant_msg]}

    # ------------------------------------------------------------------
    # Summarize (Legacy)
    # ------------------------------------------------------------------

    async def summarize(self, messages: list[Msg], **_kwargs) -> str:
        if self._config is None or self._db is None:
            return ""
        user_msgs = [
            msg for msg in messages
            if msg.role in ("user", "assistant")
            and msg.id not in self._persisted_msg_ids
        ]
        if not user_msgs:
            return ""
        batch = []
        for msg in user_msgs:
            text = (
                msg.get_text_content()
                if hasattr(msg, "get_text_content")
                else str(msg.content)
            )
            if not text.strip():
                continue
            batch.append({"role": msg.role, "content": text})
            self._persisted_msg_ids.add(msg.id)
        if batch:
            self._schedule_fast_path(batch)
        return f"Persisted {len(batch)} message(s) to graph memory."

    # ------------------------------------------------------------------
    # Private Helpers
    # ------------------------------------------------------------------

    def _schedule_fast_path(self, batch: list[dict]) -> None:
        if self._pipeline is None:
            return

        async def _do() -> None:
            try:
                await self._pipeline.fast_path(
                    messages=batch,
                    user_id=self._effective_user_id,
                    agent_id=self._effective_agent_id,
                )
                # Force flush buffered messages into episodes so data
                # is persisted even before the default batch threshold.
                await self._pipeline.flush_remaining(
                    user_id=self._effective_user_id,
                    agent_id=self._effective_agent_id,
                )
            except Exception as e:
                logger.error("Fast path failed: %s", e)

        task = asyncio.create_task(_do())
        self._pending_add_tasks.add(task)
        task.add_done_callback(self._pending_add_tasks.discard)

    async def _run_slow_path(self) -> None:
        """Process unprocessed episodes asynchronously."""
        if self._pipeline is None or self._db is None:
            return
        try:
            # Get unprocessed episodes
            if hasattr(self._db, "get_unprocessed_episodes"):
                episodes = self._db.get_unprocessed_episodes(limit=5)
            else:
                episodes = []

            for ep in episodes:
                await self._pipeline.slow_path(
                    episode_id=ep["id"],
                    user_id=self._effective_user_id,
                    agent_id=self._effective_agent_id,
                )
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error("Slow path failed: %s", e)

    @staticmethod
    def _tool_chunk_text(chunk: ToolChunk) -> str:
        parts = []
        for block in chunk.content or []:
            text = getattr(block, "text", "")
            if text:
                parts.append(str(text))
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _empty_tool_chunk() -> ToolChunk:
    return ToolChunk(
        is_last=True,
        state=ToolResultState.SUCCESS,
        content=[TextBlock(type="text", text="No relevant memories found.")],
    )
