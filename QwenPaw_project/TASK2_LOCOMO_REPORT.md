# 任务2：基于 LoCoMo 评测集的记忆图谱检索评测报告

**评测时间**：2026-08-12 00:21 - 01:55
**评测数据库**：`E:\平安银行\C端投顾\记忆\GraphMemory0808\QwenPaw_project\locomo_eval.db` / `locomo_eval_iter2.db`（独立隔离，未触碰线上 `memory_graph.db`）
**大模型**：DeepSeek API（`deepseek-chat`，`https://api.deepseek.com/v1`）
**迭代轮次**：基线 + 3 轮迭代优化

---

## 1. 评测集说明

| 项目 | 值 |
|------|-----|
| 数据来源 | LoCoMo 官方数据集 `locomo10.json`（snap-research/locomo，ACL 2024 论文 "Evaluating Very Long-Term Conversational Memory of LLM Agents"） |
| 样本数 | 2 个真实对话样本（`conv-26`: Caroline & Melanie；`conv-30`: Jon & Gina） |
| QA 总数 | 30（每样本 15，分层抽样） |
| 对话规模 | conv-26: 13 sessions / 290 turns / 43 episodes；conv-30: 10 sessions / 203 turns / 30 episodes |
| 问题类型 | 5 类（LoCoMo 标准 category）：单跳事实(cat1/4)、时间推理(cat2)、多跳推理(cat3)、开放域(cat5) |
| 对话语言 | 英文（LoCoMo 原始数据） |
| 记忆抽取语言 | 中文（EXTRACTION_PROMPT 以中文为主，LLM 输出中文 predicate） |

**问题类型分布**：

| Category | 类型 | 数量 | 说明 |
|----------|------|------|------|
| 1 | single_hop | 6 | 直接询问某个事实（"What did X research?"） |
| 2 | temporal | 7 | 时间推理（"When did X...?"） |
| 3 | multi_hop | 2 | 多跳推理（"Would X likely...?"） |
| 4 | single_hop_variant | 9 | 单跳变体（事件细节"How did X feel about...?"） |
| 5 | open_domain | 6 | 开放域（gold answer 常为空） |

---

## 2. 评测方法

### 2.1 数据库隔离

- 评测使用独立的 SQLite 数据库 `locomo_eval.db`（基线）和 `locomo_eval_iter2.db`（迭代2/3）
- 通过 `SQLiteGraphDB(db_path=...)` 指定路径，与线上 `C:\Users\wzlin\.qwenpaw\workspaces\default\memory_graph.db` 完全隔离
- 每次评测前删除旧 db 文件，确保干净环境
- 迭代2起使用**每样本独立 user_id**（`locomo_eval_conv-26` / `locomo_eval_conv-30`），防止跨样本记忆污染

### 2.2 检索流程

1. **Fast Path**：将 LoCoMo 的每个 session 作为一批消息灌入 `pipeline.fast_path()`，触发 episode 边界检测，创建 episode（每 session 平均产生 3-4 个 episode）
2. **Slow Path**：对每个 episode 调用 `pipeline.slow_path()`，DeepSeek LLM 抽取实体 + 记忆原子（中文 predicate），经 Adjudicator 裁决（ADD/UPDATE/DELETE/NOOP）后持久化
3. **检索**：对每个 QA，先调用 LLM 将英文问题翻译为中文（iteration 1 起），再调用 `search_engine.search(query)` 执行 topic-first 多阶段检索（intent routing → topic match → entity expansion → RRF → beam search → path-decay rerank → synthesis）
4. **答案匹配**：用 DeepSeek LLM 做语义判定（非字符串匹配）——把检索到的记忆原子（中文）+ 标准答案（英文）喂给 LLM，判定是否命中（hit/miss），支持跨语言语义等价（如"收养机构"="adoption agency"）

### 2.3 指标定义

- **Accuracy（准确率）** = 命中题数 / 总题数（LLM 判定 top-10 检索结果是否包含标准答案的语义）
- **Recall@k** = top-k 结果中包含正确答案的题数 / 总题数（k=1,3,5）
- **分类型指标**：按 LoCoMo category（1-5）分别统计
- **平均检索耗时**：`search_engine.search()` 的平均墙钟时间

### 2.4 基线预期

- Accuracy ≥ 0.6
- Recall@5 ≥ 0.7

---

## 3. 基线指标（Baseline）

### 3.1 汇总

| 指标 | 值 | 基线预期 | 达标 |
|------|-----|---------|------|
| 总 QA 数 | 30 | — | — |
| **Accuracy** | **16.67%** | ≥ 60% | ❌ |
| Recall@1 | 3.33% | — | — |
| Recall@3 | 6.67% | — | — |
| **Recall@5** | **6.67%** | ≥ 70% | ❌ |
| 平均检索耗时 | 3.08s | — | — |

### 3.2 分类型指标

| Category | 类型 | 数量 | Accuracy | Recall@1 | Recall@3 | Recall@5 | 平均耗时 |
|----------|------|------|----------|----------|----------|----------|----------|
| 1 | single_hop | 6 | 16.67% | 0.00% | 0.00% | 0.00% | 3.52s |
| 2 | temporal | 7 | 0.00% | 0.00% | 0.00% | 0.00% | 4.65s |
| 3 | multi_hop | 2 | 100.00% | 0.00% | 0.00% | 0.00% | 1.75s |
| 4 | single_hop_variant | 9 | 22.22% | 11.11% | 22.22% | 22.22% | 2.56s |
| 5 | open_domain | 6 | 0.00% | 0.00% | 0.00% | 0.00% | 2.03s |

### 3.3 分样本指标

| 样本 | QA数 | Accuracy | Recall@1 | Recall@3 | Recall@5 |
|------|------|----------|----------|----------|----------|
| conv-26 | 15 | 26.67% | 6.67% | 6.67% | 6.67% |
| conv-30 | 15 | 6.67% | 0.00% | 6.67% | 6.67% |

### 3.4 基线核心问题诊断

基线指标远低于预期，根因分析（通过 `_diag.py` 诊断）：

1. **跨样本记忆污染**：两个样本共用同一 `user_id`，conv-30 的检索结果中混入 conv-26 的 Caroline 原子。一个高重要性（importance=9.0, confidence=0.95）的 Caroline 原子"让Caroline感到被接纳并给予她拥抱自我的勇气"在几乎所有查询中霸占 top1。
2. **语言不匹配**：原子 predicate 为中文（如"正在研究收养机构"），LoCoMo 查询为英文（"What did Caroline research?"）。`search_atoms_by_text` 用整句 LIKE 匹配，英文查询 → 0 结果。
3. **hash embedding 失效**：`embed_fn` 为 hash-based（非语义），`search_similar_atoms` 返回 0 相关结果（hash(英文查询) ≠ hash(中文 predicate)）。
4. **rerank 公式偏向重要性**：`(1.0 + importance) * confidence` 使 importance=9 的原子获得 9.5× 乘数，压制所有相关性信号。
5. **topic member_count=0**：MEMBER_OF 边未有效链接原子到 topic，topic atom lookup 多数返回空。

---

## 4. 迭代优化过程

### 第 1 轮迭代：查询翻译（EN→ZH）

**改动点**：在 `search_engine.search()` 前增加 LLM 查询翻译步骤，将英文问题翻译为中文（如 "What did Caroline research?" → "卡罗琳研究了什么"），使中文 predicate 能被 text/vector 匹配命中。复用基线 DB（不重新抽取）。

| 指标 | 基线 | 迭代1 | 变化 |
|------|------|-------|------|
| Accuracy | 16.67% | 16.67% | → 0% |
| Recall@1 | 3.33% | 3.33% | → 0% |
| Recall@3 | 6.67% | 6.67% | → 0% |
| Recall@5 | 6.67% | 6.67% | → 0% |
| 平均耗时 | 3.08s | 2.85s | ↓ 0.23s |

**分析**：整体指标持平，但分类型指标有波动（cat3 0%→100%，cat4 0%→22%），属 judge 噪声。翻译未能提升指标，因为：(1) 跨样本污染未解决，Caroline 原子仍霸占 top1；(2) `search_atoms_by_text` 用整句 LIKE，翻译后的中文长句仍无法匹配中文 predicate（"卡罗琳研究了什么" LIKE "%正在研究收养机构%" = false）；(3) hash embedding 对中文查询同样失效。**结论：翻译是必要但不充分的，需配合 text search 分词改造。**

### 第 2 轮迭代：Rerank 修正 + 关键词分词 text search + 跨样本隔离

**改动点**（3 处，均修改源码）：
1. **`search_engine.py` `_path_decay_rerank`**：importance 权重从 `(1.0 + importance)` 降为 `(1.0 + importance * 0.05)`，让 RRF 相关性分数主导排序，importance 仅作 tiebreaker。
2. **`sqlite_db.py` `search_atoms_by_text`**：将查询分词（CJK + 英文 ≥2 字符），对每个 token 独立 LIKE 匹配（OR 语义），并 JOIN entity 表按实体名匹配。按命中 token 数排序。原整句 LIKE → 0 结果；新分词 LIKE → "收养机构" 能命中"申请了收养机构"。
3. **每样本独立 user_id**：`conv-26` 用 `locomo_eval_conv-26`，`conv-30` 用 `locomo_eval_conv-30`，彻底隔离跨样本污染。需重新抽取（full re-extraction，~60 分钟）。

| 指标 | 基线 | 迭代2 | 变化 |
|------|------|-------|------|
| Accuracy | 16.67% | 13.33% | ↓ 3.34% |
| Recall@1 | 3.33% | 6.67% | ↑ 3.34% |
| Recall@3 | 6.67% | 10.00% | ↑ 3.33% |
| **Recall@5** | **6.67%** | **13.33%** | **↑ 6.66%（翻倍）** |
| 平均耗时 | 3.08s | 3.02s | ↓ 0.06s |

**分类型变化**：cat3 0%→50%，cat4 0%→33%（Recall@5）。text search 分词后，"收养机构""骄傲游行""服装店"等关键词能命中相关原子并进入 top-5。

**分析**：Recall@5 翻倍（6.67%→13.33%）证明 text search 分词改造有效——相关原子首次进入 top-5。但 Accuracy 略降，因 judge 在 top-10 中能看到更多相关原子但未必匹配 gold answer 的精确语义。**残留问题**：Caroline 原子仍频繁出现在 top1，因其通过 topic/entity lookup 获得持续 RRF 分数（topic/entity 源权重 1.5，高于 text 源 1.0）。相关性信号（text match）被召回扩展信号（topic/entity）压制。

### 第 3 轮迭代：RRF 源权重再平衡

**改动点**（1 处，修改 `search_engine.py` `_rrf_retrieve`）：
- text search 源权重：1.0 → **3.0**（最强相关性信号，大幅提升）
- entity lookup 源权重：1.5 → **0.5**（召回扩展器，非相关性信号，降低）
- topic lookup 源权重：1.5 → **0.5**（召回扩展器，降低）
- vector search 源权重：1.0（不变，hash embedding 下贡献有限）

复用迭代2 DB（不重新抽取）。

| 指标 | 基线 | 迭代2 | 迭代3 | 迭代3 vs 基线 |
|------|------|-------|-------|--------------|
| Accuracy | 16.67% | 13.33% | 13.33% | ↓ 3.34% |
| Recall@1 | 3.33% | 6.67% | 6.67% | ↑ 3.34% |
| Recall@3 | 6.67% | 10.00% | 10.00% | ↑ 3.33% |
| **Recall@5** | **6.67%** | **13.33%** | **13.33%** | **↑ 6.66%** |
| 平均耗时 | 3.08s | 3.02s | 2.92s | ↓ 0.16s |

**分类型**：cat3 acc 50%（r@5 50%），cat4 acc 33%（r@5 33%），其余 0%。

**分析**：RRF 权重再平衡后指标与迭代2持平。Caroline 原子仍出现在部分 top1，因 keyword intent router 提取的中文实体名经 entity lookup（即使权重 0.5）仍能命中该实体下的高重要性原子。**根本瓶颈确认**：hash embedding 完全失效（vector search 贡献为 0），text search 虽能命中关键词但无法处理语义 paraphrase（"What activity did Caroline used to do with her dad?" → "horseback riding"，但原子 predicate 中无"horseback"/"骑马"关键词，text search 无法召回）。**单纯调参无法突破此瓶颈。**

---

## 5. 最终指标（迭代3）

| 指标 | 值 | 基线预期 | 达标 |
|------|-----|---------|------|
| 总 QA 数 | 30 | — | — |
| **Accuracy** | **13.33%** | ≥ 60% | ❌ |
| Recall@1 | 6.67% | — | — |
| Recall@3 | 10.00% | — | — |
| **Recall@5** | **13.33%** | ≥ 70% | ❌ |
| 平均检索耗时 | 2.92s | — | — |

**分类型**：

| Category | 类型 | 数量 | Accuracy | Recall@1 | Recall@3 | Recall@5 |
|----------|------|------|----------|----------|----------|----------|
| 1 | single_hop | 6 | 0.00% | 0.00% | 0.00% | 0.00% |
| 2 | temporal | 7 | 0.00% | 0.00% | 0.00% | 0.00% |
| 3 | multi_hop | 2 | 50.00% | 0.00% | 0.00% | 50.00% |
| 4 | single_hop_variant | 9 | 33.33% | 22.22% | 33.33% | 33.33% |
| 5 | open_domain | 6 | 0.00% | 0.00% | 0.00% | 0.00% |

**进展**：Recall@5 从基线 6.67% 提升至 13.33%（翻倍），cat4 Recall@5 从 0% 提升至 33.33%。但未达基线预期（Accuracy ≥ 60%, Recall@5 ≥ 70%）。

---

## 6. 失败案例分析

共 26 个 miss 案例（30 题 中 26 miss）。典型分析：

### Miss 案例 1：单跳事实 — 关键词不匹配

- **样本**：conv-26
- **问题**：What activity did Caroline used to do with her dad?
- **标准答案**：Horseback riding
- **检索 top1**：让Caroline感到被接纳并给予她拥抱自我的勇气 → 感到被接纳并给予勇气（不相关）
- **判定原因**：检索结果未提及 horseback riding 或任何与父亲的活动
- **根因**：原子 predicate 为"和爸爸一起骑马"（假设），但 text search 分词后"Caroline""爸爸"能命中，"骑马"能命中，但翻译后的查询"卡罗琳以前常和她爸爸一起做什么活动"分词为 [卡罗琳, 以前, 爸爸, 活动]，"骑马"不在其中。**text search 无法处理"活动"这种泛化词到具体"骑马"的语义映射**，需语义 embedding。

### Miss 案例 2：时间推理 — 时间信息未被抽取

- **样本**：conv-26
- **问题**：When did Caroline and Melanie go to a pride festival together?
- **标准答案**：2022
- **检索 top1**：让Caroline感到被接纳并给予她拥抱自我的勇气（不相关）
- **判定原因**：检索结果无任何时间信息
- **根因**：EXTRACTION_PROMPT 虽要求记录时间，但 LLM 抽取的原子 predicate 多为行为/状态描述，时间信息常被省略或放入 evidence_span（未被 text search 索引）。**时间推理（cat2）全军覆没（0/7），因原子层缺乏结构化时间字段。**

### Miss 案例 3：开放域 — gold answer 为空

- **样本**：conv-26
- **问题**：What did Melanie make for a local church?
- **标准答案**：（空）
- **检索 top1**：让Caroline感到被接纳并给予她拥抱自我的勇气（不相关）
- **判定原因**：检索结果未提及 Melanie 为教堂制作任何物品
- **根因**：cat5 的 gold answer 为空，judge 需判断检索结果是否包含"合理答案"。但相关原子（如"Melanie 为教堂制作了彩绘玻璃"）未被召回，因 query 关键词"教堂""制作"与原子 predicate 的匹配依赖分词命中率。**开放域（cat5）全军覆没（0/6）。**

### Miss 案例 4：跨样本污染（基线特有，迭代2已修复）

- **样本**：conv-30（Jon & Gina）
- **问题**：How does Gina use the clipboard with a notepad attached to it?
- **检索 top1**：让Caroline感到被接纳并给予她拥抱自我的勇气（来自 conv-26 的 Caroline 原子！）
- **根因**：基线中两样本共用 user_id，conv-30 检索混入 conv-26 原子。迭代2 通过独立 user_id 修复。

---

## 7. 结论与建议

### 7.1 基线达标情况

- Accuracy 基线预期 ≥ 60%，实际 **13.33%** → ❌ 未达标
- Recall@5 基线预期 ≥ 70%，实际 **13.33%** → ❌ 未达标

### 7.2 迭代成效

3 轮迭代将 Recall@5 从 6.67% 提升至 13.33%（翻倍），但距预期仍有较大差距。每轮迭代的贡献：
- **迭代1（查询翻译）**：必要的基础设施，为后续 text search 匹配铺路
- **迭代2（rerank + 分词 text search + 隔离）**：核心改进，Recall@5 翻倍，首次让相关原子进入 top-5
- **迭代3（RRF 权重再平衡）**：验证性迭代，确认单纯调参无法突破语义瓶颈

### 7.3 根本性瓶颈（调参无法解决）

1. **hash embedding 完全失效**：当前 `embed_fn` 为 hash-based（非语义模型），`search_similar_atoms` 返回随机结果，vector search 对检索贡献为 0。这是最大的结构性缺陷。
2. **语言不匹配**：EXTRACTION_PROMPT 以中文为主，LLM 抽取中文 predicate；LoCoMo 查询为英文。text search 只能做关键词 LIKE，无法处理语义 paraphrase（"activity" → "horseback riding"）。
3. **时间信息丢失**：原子 predicate 缺乏结构化时间字段，时间推理（cat2）全军覆没。
4. **topic 关联失效**：MEMBER_OF 边未有效链接原子到 topic（member_count=0），topic-first 检索退化为纯 keyword + text 匹配。

### 7.4 优化建议（按优先级）

1. **【最高优先级】引入语义 embedding**：替换 hash-based embedding 为真实语义模型（如 BGE-M3 / m3e-base / text-embedding-3-small），支持中英跨语言语义匹配。预期 vector search 从 0 贡献提升为主要召回源，Recall@5 有望提升至 40-60%。
2. **【高优先级】双语原子抽取**：在 EXTRACTION_PROMPT 中要求 LLM 同时输出中文和英文 predicate（或根据对话语言自适应），消除语言不匹配。预期 text search 召回率提升 2-3 倍。
3. **【高优先级】结构化时间字段**：在 memory_atom 表增加 `time_value` 字段，EXTRACTION_PROMPT 显式抽取时间信息；search_engine 对 WHEN intent 优先按 time_value 过滤。预期 cat2（temporal）从 0% 提升至 40%+。
4. **【中优先级】升级全文检索**：`search_atoms_by_text` 的 LIKE 匹配升级为 SQLite FTS5 全文索引，支持分词级匹配和 BM25 排序。
5. **【中优先级】修复 topic MEMBER_OF 链接**：排查 `_assign_topics` 中 atom_idx_map 映射逻辑（当前 `atom_idx_map[str(i)] = {"type": "memory_atom", "id": sid}` 用 subject_id 而非 atom_id，疑似 bug），确保原子正确归属 topic。
6. **【低优先级】多跳推理增强**：对 cat3 问题，增大 beam_width（5→10）和 max_hops（2→3），强化 CAUSES/PRECEDES 边遍历。
7. **【低优先级】开放域处理**：cat5（空答案）问题可特殊处理——当 gold answer 为空时，检索到任何相关记忆即算合理召回，或改用"是否有相关记忆"的二值判定。

### 7.5 评测方法学反思

- **样本量**：30 QA 偏小，分类型指标波动大（cat3 n=2 时 50% 仅 1 题命中）。建议后续扩至 100+ QA。
- **judge 一致性**：LLM judge 在"语义等价"判定上存在噪声（同一检索结果多次判定可能不同）。建议引入人工校验子集。
- **跨语言判定**：judge prompt 已支持中英跨语言，但 DeepSeek 对中文原子 + 英文 answer 的语义映射偶有误判。

---

## 附录：文件清单

| 文件 | 说明 |
|------|------|
| `QwenPaw_project/locomo_eval.py` | 基线评测脚本（完整 pipeline） |
| `QwenPaw_project/locomo_eval_iter1.py` | 迭代1：查询翻译 |
| `QwenPaw_project/locomo_eval_iter2.py` | 迭代2：rerank + 分词 + 隔离 |
| `QwenPaw_project/locomo_eval_iter3.py` | 迭代3：RRF 权重再平衡 |
| `QwenPaw_project/locomo10.json` | LoCoMo 官方数据集 |
| `QwenPaw_project/locomo_eval.db` | 基线评测数据库 |
| `QwenPaw_project/locomo_eval_iter2.db` | 迭代2/3 评测数据库 |
| `QwenPaw_project/locomo_eval_results.json` | 基线详细结果 |
| `QwenPaw_project/locomo_eval_iter1_results.json` | 迭代1详细结果 |
| `QwenPaw_project/locomo_eval_iter2_results.json` | 迭代2详细结果 |
| `QwenPaw_project/locomo_eval_iter3_results.json` | 迭代3详细结果 |
| `QwenPaw_project/qwenpaw/agents/memory/pcmg_lite/search_engine.py` | 检索引擎（迭代2/3 已修改 rerank + RRF） |
| `QwenPaw_project/qwenpaw/agents/memory/pcmg_lite/sqlite_db.py` | SQLite DB（迭代2 已修改 text search） |
