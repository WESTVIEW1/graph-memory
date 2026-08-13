# -*- coding: utf-8 -*-
"""LLM-first 4-operation adjudicator with rule-based fallback.

Core design: LLM makes the primary decision; rules only kick in as
a safety net for trivial cases (exact duplicates, explicit forget requests).
"""

from __future__ import annotations

import json
import hashlib
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple
from dataclasses import dataclass, field

from .prompts import ADJUDICATION_PROMPT

logger = logging.getLogger(__name__)


@dataclass
class AdjudicationResult:
    operation: str  # ADD | UPDATE | DELETE | NOOP
    target_memory_id: Optional[str] = None
    reason_code: str = ""
    reason: str = ""
    confidence: float = 0.5
    suggested_merge_info: str = ""
    rule_triggered: str = ""


@dataclass
class AdjudicatorConfig:
    """Thresholds for rule-based fast-path (safety net)."""

    exact_hash_match: bool = True  # 完全相同 → NOOP
    confidence_threshold_delete: float = 0.6
    min_confidence_add: float = 0.3  # below this → NOOP (noise filter)
    candidate_top_k: int = 5  # existing memories to compare against


# ---------------------------------------------------------------------------
# Rule-based safety net (only for trivial cases)
# ---------------------------------------------------------------------------

# Patterns that indicate a DELETE request
DELETE_TRIGGER_PATTERNS = [
    "忘记了", "不记得了", "别再提", "忘掉", "不要了",
    "取消了", "不做了", "不再", "不是我说的", "撤回",
    "forget", "delete", "remove", "cancel",
]


def _is_exact_duplicate(
    new_atom: dict, existing_atom: dict
) -> bool:
    """Quick text-level duplicate check (safety net only)."""
    for field in ("subject_id", "predicate", "object_value"):
        nv = str(new_atom.get(field, "")).strip().lower()
        ev = str(existing_atom.get(field, "")).strip().lower()
        if nv != ev:
            return False
    return True


def _detect_delete_intent(text: str) -> bool:
    """Quick pattern match for DELETE (safety net only)."""
    text_lower = text.lower()
    for pat in DELETE_TRIGGER_PATTERNS:
        if pat in text_lower:
            return True
    return False


def _hash_atom(atom: dict) -> str:
    """Content hash for exact dedup."""
    s = json.dumps(
        {
            k: atom.get(k, "")
            for k in ("subject_id", "predicate", "object_value")
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.md5(s.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Main Adjudicator
# ---------------------------------------------------------------------------


class Adjudicator:
    """LLM-first memory adjudicator.

    工作流：
    1. 快速规则检查（仅处理极端明确的情况）
    2. LLM 决策（核心）
    3. 规则兜底（LLM 失败时退回规则）
    """

    def __init__(self, config: Optional[AdjudicatorConfig] = None):
        self.config = config or AdjudicatorConfig()
        self._hash_cache: Dict[str, str] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def adjudicate(
        self,
        candidate: dict,
        existing_memories: List[dict],
        episode_summary: str = "",
        llm_call: Any = None,
    ) -> AdjudicationResult:
        """Main adjudication entry point.

        Args:
            candidate:  {subject_id, predicate, object_value, confidence,
                         evidence_span, ...}
            existing_memories: list of matching existing atoms
            episode_summary: brief summary of source episode
            llm_call: async function (prompt) -> str  (LLM JSON response)
        """
        # Step 1: Safety net — exact duplicate
        for ext in existing_memories:
            if _is_exact_duplicate(candidate, ext):
                logger.debug("Adjudicator[rule]: exact duplicate → NOOP")
                return AdjudicationResult(
                    operation="NOOP",
                    target_memory_id=ext["id"],
                    reason_code="DUPLICATE",
                    reason="完全相同的记忆已存在（内容指纹匹配）",
                    confidence=0.99,
                    rule_triggered="exact_hash_match",
                )

        # Step 2: Safety net — DELETE intent
        candidate_text = (
            str(candidate.get("predicate", ""))
            + " "
            + str(candidate.get("object_value", ""))
        )
        if _detect_delete_intent(candidate_text):
            logger.debug("Adjudicator[rule]: delete intent detected → DELETE")
            return AdjudicationResult(
                operation="DELETE",
                reason_code="USER_FORGET",
                reason="检测到遗忘/撤销意图",
                confidence=0.85,
                rule_triggered="delete_pattern_match",
            )

        # Step 3: Primary — LLM decides
        if llm_call:
            try:
                result = await self._llm_adjudicate(
                    candidate, existing_memories, episode_summary, llm_call
                )
                if result is not None:
                    result.rule_triggered = "llm"
                    return result
            except Exception as e:
                logger.warning(
                    f"LLM adjudication failed: {e}, falling back to rules"
                )

        # Step 4: Fallback — rule-based decision
        return self._rule_fallback(candidate, existing_memories)

    # ------------------------------------------------------------------
    # LLM primary path
    # ------------------------------------------------------------------

    async def _llm_adjudicate(
        self,
        candidate: dict,
        existing_memories: List[dict],
        episode_summary: str,
        llm_call: Any,
    ) -> Optional[AdjudicationResult]:
        """Ask LLM to decide ADD/UPDATE/DELETE/NOOP."""

        # Format candidate
        subject = candidate.get("subject_id", "未知")
        predicate = candidate.get("predicate", "")
        object_value = (
            candidate.get("object_value", "")
            or f"[实体] {candidate.get('object_id', '')}"
        )
        evidence_span = candidate.get("evidence_span", "")

        # Format existing memories
        existing_lines = []
        for i, mem in enumerate(existing_memories[: self.config.candidate_top_k]):
            existing_lines.append(
                f"{i+1}. [{mem.get('id','?')[:8]}] "
                f"谓词: {mem.get('predicate','')} | "
                f"宾语: {mem.get('object_value','?')} | "
                f"置信度: {mem.get('confidence','?')} | "
                f"状态: {mem.get('status','active')}"
            )

        prompt = ADJUDICATION_PROMPT.format(
            subject=subject,
            predicate=predicate,
            object_value=object_value,
            episode_summary=episode_summary or "未知 episode",
            evidence_span=evidence_span,
            existing_memories="\n".join(existing_lines) or "（无已有记忆）",
        )

        response = await llm_call(prompt)

        # Parse LLM response
        try:
            data = json.loads(response) if isinstance(response, str) else response

            # Validate
            op = data.get("operation", "NOOP").upper()
            if op not in ("ADD", "UPDATE", "DELETE", "NOOP"):
                logger.warning(f"Unknown operation: {op}, defaulting to NOOP")
                op = "NOOP"

            return AdjudicationResult(
                operation=op,
                target_memory_id=data.get("target_memory_id"),
                reason_code=data.get("reason_code", ""),
                reason=data.get("reason", ""),
                confidence=float(data.get("confidence", 0.5)),
                suggested_merge_info=data.get("suggested_merge_info", ""),
                rule_triggered="llm",
            )
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.warning(f"Failed to parse LLM adjudication: {e}")
            return None

    # ------------------------------------------------------------------
    # Rule-based fallback
    # ------------------------------------------------------------------

    def _rule_fallback(
        self,
        candidate: dict,
        existing_memories: List[dict],
    ) -> AdjudicationResult:
        """Safe, conservative rule-based decision when LLM is unavailable."""
        cand_conf = float(candidate.get("confidence", 0.5))

        # Too low confidence → don't store
        if cand_conf < self.config.min_confidence_add:
            return AdjudicationResult(
                operation="NOOP",
                reason_code="INSUFFICIENT_INFO",
                reason=f"候选置信度({cand_conf})低于阈值({self.config.min_confidence_add})",
                confidence=cand_conf,
                rule_triggered="low_confidence_filter",
            )

        # Check for semantic overlap with existing
        best_match = None
        best_score = 0.0
        for ext in existing_memories:
            score = self._semantic_overlap_score(candidate, ext)
            if score > best_score:
                best_score = score
                best_match = ext

        if best_match and best_score > 0.85:
            # Very similar — UPDATE (new info may be richer)
            return AdjudicationResult(
                operation="UPDATE",
                target_memory_id=best_match["id"],
                reason_code="MORE_COMPLETE",
                reason=f"与已有记忆高度重叠(score={best_score:.2f}), 用新信息更新",
                confidence=best_score,
                rule_triggered="semantic_overlap_rule",
            )
        elif best_match and best_score > 0.5:
            return AdjudicationResult(
                operation="UPDATE",
                target_memory_id=best_match["id"],
                reason_code="VALUE_CHANGED",
                reason=f"存在部分重叠(score={best_score:.2f}), 可能更新",
                confidence=0.6,
                rule_triggered="partial_overlap_rule",
            )
        else:
            return AdjudicationResult(
                operation="ADD",
                reason_code="NEW_SLOT",
                reason="未找到语义重叠的已有记忆",
                confidence=0.7,
                rule_triggered="new_slot_rule",
            )

    def _semantic_overlap_score(self, a: dict, b: dict) -> float:
        """Simple Jaccard-like overlap on tokenized predicate+object."""
        def tokens(d: dict) -> set:
            t = (str(d.get("predicate", "")) + " " + str(d.get("object_value", ""))).lower()
            import re
            return set(re.findall(r"\w+", t))
        ta, tb = tokens(a), tokens(b)
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / max(len(ta | tb), 1)


# ---------------------------------------------------------------------------
# Batch adjudicate helper
# ---------------------------------------------------------------------------

async def adjudicate_batch(
    adjudicator: Adjudicator,
    candidates: Sequence[dict],
    existing_memories: List[dict],
    episode_summary: str,
    llm_call: Any = None,
) -> List[Tuple[dict, AdjudicationResult]]:
    """Process multiple candidates and return (candidate, result) pairs."""
    results = []
    for cand in candidates:
        result = await adjudicator.adjudicate(
            cand, existing_memories, episode_summary, llm_call
        )
        results.append((cand, result))
    return results
