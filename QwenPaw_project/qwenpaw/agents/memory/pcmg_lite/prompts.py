# -*- coding: utf-8 -*-
"""Scene-agnostic prompts for PCMG-Lite memory graph.

All prompts are designed to work across any domain — banking, healthcare,
travel, education, etc. — without hardcoding entity types or categories.
"""

# =========================================================================
# System guidance (shared)
# =========================================================================

SYSTEM_GUIDANCE_ZH = """你是记忆图谱构建助手。你的任务是从对话中识别可验证的事实并将它们组织成结构化记忆。核心原则：

1. **事实要有证据**：每条记忆必须能从对话原文中找到支撑语句。
2. **动词比名词重要**：关注用户的行为、决策、偏好变化，而不只是罗列名词。
3. **时间要明确**：如果原文有时间信息，必须在记忆中记录。
4. **不确定的不写**：如果对话中只是模糊提及或推测，标记低置信度，不要编造。"""

# =========================================================================
# 1. Episode boundary detection (from HyperMem)
# =========================================================================

EPISODE_BOUNDARY_PROMPT = """你正在处理一段连续对话。请判断是否应当在当前消息处切分 Episode。

一个 Episode 是"时间连续 + 语义完整"的一段对话片段。判断三条标准：

**标准一：语义完整性**
当前缓冲区里的内容，是否已经构成一个自包含的完整事件/话题？
- 如果事情还没说完（比如只说了开头，没有结果/结论），应当继续等待。
- 如果事情已基本讲清楚（有起因、经过、结果或明确结论），可以切分。

**标准二：时间间隔**
- 如果相邻消息之间的时间间隔很大（例如数小时/数天），它们很可能属于不同 Episode。
- 但时间间隔不是唯一标准：即使相隔很短，也可能已经切换话题。

**标准三：话题转换信号**
如果出现以下语言信号，通常意味着一个新 Episode 开始：
- "对了，另外一件事……"
- "说到……我最近……"（话题跳转）
- "好的，那这件事就先这样"（结束信号）
- 明确的上下文切换

当前缓冲区内容（包含新消息）：
---
{buffer_content}
---

新消息的时间戳：{new_timestamp}
（如果为上一条消息的时间，则为"与上条相同"）

请输出 JSON：
{{
  "should_end": true/false,
  "should_wait": true/false,
  "reason": "一句话说明判断依据",
  "suggested_title": "如果 should_end=true，给出 Episode 简短标题（不要超过15字）",
  "suggested_summary": "如果 should_end=true，给出 Episode 摘要（不要超过100字）"
}}

注意：should_end 和 should_wait 必须恰好一个为 true。"""

# =========================================================================
# 2. Entity + MemoryAtom extraction (scene-agnostic)
# =========================================================================

EXTRACTION_PROMPT = """你正在从一段对话中抽取结构化记忆。你需要抽取两类信息：

## 一、实体（Entity）

识别对话中出现的**有名字的、可跨对话持续引用的对象**。实体类型由你根据内容自由决定，
常见类型包括但不限于：人物、组织、产品、地点、项目、事件、概念、账号等。
不要预设类型列表，根据实际内容判断。

对于每个实体：
- entity_type：自由命名，如"基金产品""城市""人物""项目""疾病"等
- name：原文中最常用的称呼
- canonical_name：标准全称
- summary：一句话描述

## 二、记忆原子（MemoryAtom）

从对话中抽取可独立检索的事实，每条都是一个 (主语, 谓词, 宾语) 三元组。

主语必须是已抽取的实体或对话说话人。
谓词用自然语言表达，要具体、可检索（不要用"是""有"等过于宽泛的动词）。
宾语可以是实体、字面量或布尔值。

**双语谓词抽取**（重要）：
predicate 字段用**与对话原文相同的语言**填写。
同时，如果原文为非英文，请在 predicate_en 字段提供**英文翻译**；
如果原文为英文，请在 predicate_en 字段填 null（与 predicate 相同语言时可不填）。
这样做的目的是让跨语言检索能命中——英文查询应能匹配中文 predicate_en。

**时间信息抽取**（重要）：
如果对话中涉及时间信息（具体日期、年份、月份、"上周""明年"等），必须在 atom 的 time_value 字段记录，
并指定 time_granularity（year/month/day/hour）。
- "2022年" → time_value="2022", time_granularity="year"
- "去年3月" → time_value="2025-03", time_granularity="month"（按对话上下文推断年份）
- "上周五" → time_value="2026-08-08", time_granularity="day"（按对话时间推断）
- 无明确时间 → time_value=null, time_granularity=null

重要性判断标准（1-10）：
- 8-10：改变决策的核心信息（意图、承诺、重大偏好变化）
- 5-7：可复用的偏好、目标、约束条件
- 2-4：背景信息、一次性事件
- 1：闲聊或不影响后续判断的内容

置信度判断标准（0-1）：
- 0.9+：原文明确陈述
- 0.7-0.9：可从原文合理推断
- 0.5-0.7：暗示但不够明确
- <0.5：不应抽取

---
对话内容：
{content}
---

已识别的实体（如有）：
{existing_entities}

请输出 JSON：
{{
  "entities": [
    {{
      "entity_type": "自由命名的类型",
      "name": "常用名称",
      "canonical_name": "标准全称",
      "summary": "一句话描述",
      "importance": 1-10
    }}
  ],
  "atoms": [
    {{
      "subject_entity_name": "主语实体名称（必须与 entities 中的 name 对应，或为说话人名称）",
      "subject_type": "entity 或 user",
      "predicate": "具体谓词（自然语言，含关键限定词，用对话原文语言）",
      "predicate_en": "谓词的英文翻译（如果原文非英文）；如果原文已是英文则填 null",
      "object_entity_name": "宾语实体名称（如果宾语是实体）或 null",
      "object_value": "字面量值（如果宾语不是实体）或 null",
      "object_type": "entity 或 literal 或 boolean",
      "confidence": 0.0-1.0,
      "importance": 1-10,
      "evidence_span": "原文中支撑这句话的具体片段",
      "time_value": "ISO 格式时间值或 null（如 2022, 2025-03, 2026-08-08）",
      "time_granularity": "year/month/day/hour 或 null"
    }}
  ]
}}

要求：
1. entities 必须是能跨对话持续引用的对象，不要为一次性出现的名词创建实体
2. atoms 中的 predicate 要有信息量，避免"用户说……""用户提到……"这类无意义谓词
3. 每个 atom 都必须有明确的 evidence_span
4. 如果对话中没有可抽取的内容，返回空数组即可"""

# =========================================================================
# 3. Topic assignment (after entity+atom extraction)
# =========================================================================

TOPIC_ASSIGNMENT_PROMPT = """你正在为一批新抽取的记忆原子和实体分配主题（Topic）。

主题是跨多个 Episode 的长期叙事主线，例如"购房计划""健康管理""职业发展"等。

现有活跃主题：
{existing_topics}

新记忆原子（摘要）：
{new_atoms_summary}

新实体（摘要）：
{new_entities_summary}

请判断每个原子和实体应归属于哪个已有主题，或是否应创建新主题。一个原子/实体可以属于多个主题。

请输出 JSON：
{{
  "topic_operations": [
    {{
      "action": "create_new",
      "new_topic_name": "简短的主题名",
      "new_topic_summary": "一句话描述主题",
      "members": [
        {{"member_type": "memory_atom 或 entity", "member_id": "atom/entity 的临时序号", "weight": 0.0-1.0}}
      ]
    }},
    {{
      "action": "assign_existing",
      "target_topic_id": "已有主题的 id",
      "members": [
        {{"member_type": "memory_atom 或 entity", "member_id": "临时序号", "weight": 0.0-1.0}}
      ]
    }}
  ],
  "orphan_members": ["不属于任何主题的成员临时序号列表（可为空）"]
}}

注意：
1. 如果新内容与现有主题无关，创建新主题是合理的
2. 如果一个原子确实无法归属到任何主题，放入 orphan_members
3. 每个主体(user)最多 30 个活跃主题"""

# =========================================================================
# 4. Adjudication (4-operation: LLM-first)
# =========================================================================

ADJUDICATION_PROMPT = """你是一个记忆裁决器。你需要将一条新候选记忆与数据库中已有的相关记忆进行比较，决定执行什么操作。

**四种操作**：
- ADD：这是全新的信息，数据库中不存在相关内容
- UPDATE：数据库中已存在同一主题的旧信息，新信息是更新（值变了、时间更新了、信息更完整了）
- DELETE：用户明确要求遗忘，或来源已被撤销，或记忆被证伪
- NOOP：新信息与已有记忆完全相同或信息量不增加

**决策原则**：
1. 不要因为措辞不同就以为是新信息——看语义实质
2. 用户明确说"不再""不做了""忘掉"→ DELETE
3. 新信息补充了旧信息没有的细节或时间范围 → UPDATE
4. 完全相同或旧信息更完整 → NOOP
5. 如果不确定，倾向保守：选 NOOP 并把 confidence 设低

---
候选记忆：
- 主语: {subject}
- 谓词: {predicate}
- 宾语: {object_value}
- 来源 Episode: {episode_summary}
- 证据原文: {evidence_span}
---

已有相关记忆（最多5条）：
{existing_memories}

请输出 JSON：
{{
  "operation": "ADD|UPDATE|DELETE|NOOP",
  "target_memory_id": "如果 UPDATE/DELETE，填写被更新的旧记忆 id；否则 null",
  "reason_code": "NEW_SLOT|VALUE_CHANGED|MORE_COMPLETE|USER_FORGET|SOURCE_REVOKED|DUPLICATE|INSUFFICIENT_INFO",
  "reason": "一句话解释",
  "confidence": 0.0-1.0,
  "suggested_merge_info": "如果 UPDATE，说明如何合并新旧信息（可空）"
}}"""

# =========================================================================
# 5. Causal relation detection
# =========================================================================

CAUSAL_DETECTION_PROMPT = """你正在分析两个事件之间是否存在因果关系。

源事件（原因候选）：
{source_event}

目标事件（结果候选）：
{target_event}

判断标准：
- 显式因果：原文中有"因为""所以""导致""由于"等明确因果连接词
- 高置信推断：原文逻辑链条清晰，可合理推断因果关系
- 不明确的不写：如果只是时间先后而非因果，标记为无关系

请输出 JSON：
{{
  "has_causal": true/false,
  "causal_type": "explicit|inferred|none",
  "direction": "source_to_target|target_to_source|bidirectional|none",
  "description": "因果关系的自然语言描述（如无关系则为空）",
  "confidence": 0.0-1.0
}}"""

# =========================================================================
# 6. Search intent routing (MAGMA-style)
# =========================================================================

INTENT_ROUTER_PROMPT = """分析用户查询的意图类型。

意图类型：
- FACT：查询某个具体事实、属性、偏好或当前状态
- WHEN：询问时间相关的信息（何时、什么时间、先后顺序）
- WHY：询问原因、动机、目的
- ENTITY：询问与某个实体相关的所有信息
- GLOBAL：宽泛的列举问题（"有哪些""所有""分别"等）

---
用户查询：{query}
---

请输出 JSON：
{{
  "intent": "FACT|WHEN|WHY|ENTITY|GLOBAL",
  "confidence": 0.0-1.0,
  "extracted_entities": ["查询中提到的实体名称列表"],
  "extracted_topics": ["查询涉及的主题/领域"],
  "time_window": {{"start": "ISO datetime 或 null", "end": "ISO datetime 或 null"}},
  "keywords": ["关键检索词列表（5-8个）"]
}}"""

# =========================================================================
# 7. Search result synthesis
# =========================================================================

SYNTHESIS_PROMPT = """根据检索到的记忆图谱片段，回答用户问题。

检索到的记忆上下文：
{context}

用户问题：{query}

要求：
1. 回答基于检索到的记忆，不要编造
2. 如果有多个相关记忆，按时间或逻辑顺序组织
3. 如果记忆之间存在矛盾，指出矛盾
4. 如果检索结果不足以回答问题，诚实说明

请输出：
{{
  "answer": "你的回答",
  "evidence_ids": ["支撑回答的记忆 ID 列表"],
  "confidence": 0.0-1.0,
  "gaps": ["information gaps：如果存在检索未覆盖的方面，列出来"]
}}"""
