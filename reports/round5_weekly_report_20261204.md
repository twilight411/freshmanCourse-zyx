# 本周任务与完成情况说明（2026-11-28 ~ 2026-12-04）

整理人：朱雅轩。日期：2026-12-04。形式与 4.2 相同：任务说明 → 完成情况 → 证据 → 问题与风险 → 下一步 → AI 使用与核实 → 复盘。

本周工作主线：在第 4 轮「人工结构编排 + 查询记忆」验收（11-27 已提交，commit `36c8184`）基础上，做两件事——**（一）检验查询记忆/错题卡能否泛化到未参与制卡的留出题（第六阶段，结论为负结果，如实报告）**；**（二）把方法收敛为 GrainSQL 单候选流水线，搭统一对比评测套件完成跨模型全量对比与消融，并完成论文 draft-1.5 → draft-2 → draft-2.1（ACL 8 页）修订**。

---

## 1. 任务说明（任务、目标、验收标准）

| # | 任务 | 目标 | 验收标准（可判定对错） |
|---|---|---|---|
| A | 第六阶段错题卡留出验证 | 检验从 53 道错题提炼的错题卡（含 3 张冻结卡）对**未参与制卡/调参**的留出题是否有净增益 | ① 样本清单在模型调用前冻结；② 两臂共享同一份 N1/N2 与 N4 初稿、同一 SQLite 快照；③ 报告 EX 净增、0→1 / 1→0、放行改动数与误触发；④ 逐题证据 JSON 可复算 |
| B | 统一多模型对比评测套件 | 同一模型、同一 BIRD Dev 2024 题集上公平对比 Direct / DAIL-SQL / MAC-SQL / GrainSQL | ① 断点续跑；② 统一离线 EX 评分与配对 McNemar；③ 输出对比表（EX、token、延迟）；④ 不改动任何冻结归档 |
| C | 四个隔离消融 pilot | 在冻结上游输出上单独评估：eager schema 元数据、投影剪枝、未解析绑定去锚定、证据公式审计 | ① 只读复用冻结 `upstream.jsonl`（0 次上游 LLM 调用）；② 独立目录写 checkpoint；③ 报告配对 0→1 / 1→0 与 exact p；④ 负结果如实入表 |
| D | 论文修订（draft-1.5→2→2.1） | 将实验报告腔初稿修订为 ACL 8 页投稿稿 | ① 逐句逻辑链审校文档；② 中英文对照；③ `main.pdf` 编译通过；④ 全文数字与冻结评分口径一致（1,532 scorable / held-out 1,033） |

---

## 2. 完成情况（逐条对照验收标准）

### 任务 A：第六阶段错题卡留出验证 —— 已完成（结论为负结果）

- 标准①②③④均满足。两轮实验均先冻结样本、两臂共享初稿、Gold 只进终点评分：
  - **42 题留出对照**（11-30，样本与制卡 53 题不重叠）：无记忆 17/42 vs 三卡 17/42，**净增 0**；三卡召回 32 题但**放行改动 0**，已正确的 17 题全部保留，无误改也无法估计放行后误改率。
  - **54 题冻结外验**（11-30，排除制卡 53 题与调参 42 题）：无记忆 27/54 vs 冻结三卡 27/54，**净增 0**；实际改动 2 题均 0→0。
- **发现的真问题（不回避）**：`D24-1279` 题面写 percentage 但附带公式明确 `×1.0` 给小数比例，百分数卡仍把 0.32163 放大成 32.16266——**证据门缺单位一致性检查，属规则级误触发**，已单独记录为待修缺陷。
- 结论：错题卡「召回→证据门→放行」链路当前**只证明了不误伤（0 回归），未证明有增益**；瓶颈在放行门槛与卡片粒度，不在检索召回。

### 任务 B：统一对比评测套件 —— 已完成

- 标准①②③④均满足。新增 `benchmark/run_comparison.py`（统一入口、断点续跑、分层抽样）、`benchmark/llm_provider.py`（OpenAI 兼容客户端 + 按模型配置隔离的 CRN 精确请求缓存）、`benchmark/README.md`（命令与口径）。
- deepseek-flash 批次（`whu-deepseek-v4-flash-dev500`）已出对比表：公共完成 967 题、可评分 **965** 题上——Direct 64.66% / DAIL-Final 66.11% / MAC-SQL 68.81% / GrainSQL-full 68.29%；GrainSQL 对 MAC-SQL 净 −5 题（p=0.7249，**不显著**）。该子集口径与论文全量 1,532 口径分列，不混用。

### 任务 C：四个隔离消融 pilot —— 已完成（含 1 个明确负结果）

均满足只读复用冻结上游、独立 checkpoint 目录、配对评分三条标准（deepseek-flash，另含 1 组 gpt-6-luna）：

| Pilot | 子集 | 结果（子集 EX） | 配对结论 |
|---|---|---|---|
| eager schema 元数据（`pilot_schema_context`） | 942 选 / 929 评分 | 576/929 | **负结果**：eager 注入反而 22→27（−5, p=0.5682），prompt +870/题；同元数据改按需注入（3.1% 查询）则 15→0（p=6.10×10⁻⁵） |
| 投影剪枝（`pilot_projection_pruning`） | 328 道多列查询 | 182/328 | 全量口径 30→1（p=2.98×10⁻⁸），45/328 改动、0 守卫拒绝 |
| 未解析绑定去锚定（`pilot_deanchor_unresolved`） | 219 道 fallback | 120/219 | 11→5（+6），且摊薄省 155 prompt tokens |
| 证据公式审计（`pilot_evidence_formula`） | 72 道欠翻译 | 45/72 | 1→0（轻量扩展，如实标注收益极小） |
| 投影剪枝（gpt-6-luna 侧） | 318 道多列查询 | 154/318 | 全量口径 8→0（p=0.0078），且 8 题全部落在 held-out  unseen split |

### 任务 D：论文修订 —— 已完成（投稿前检查仍在继续）

- 标准①②③满足：`paper/draft-1.5/AUDIT_AND_LOGIC_CHAIN.md` 完成 draft-1.4→1.5 逐句逻辑链审校（防御性口吻、实验报告腔、超长句逐处对照修订）；draft-1.5/2/2.1 均附中英对照 `.zh.md`；`paper/draft-2.1/main.pdf` 于 12-04 编译通过。
- 标准④数字口径已统一为全量 1,532 scorable / held-out 1,033（审校文档中记录了 965 子集口径与全集口径混排问题的修正）。
- 论文主结果（gpt-6-luna，BIRD Dev 2024）：**66.12% EX**（1,013/1,532），胜 Direct +7.25pp（p=3.39×10⁻¹⁶）、DAIL-Final +3.72pp（p=4.50×10⁻⁵）、MAC-SQL **+2.15pp（p=0.0109）**，prompt tokens −34.0%；held-out 1,033 题 **66.41%**（对 MAC +2.52pp，p=0.0138）；BIRD 2025.11 金标零生成重评分 69.82% / held-out 70.33%；deepseek-flash 全量 **69.04%** 排名第一（对 MAC 68.97%，prompt tokens −16.6%）。

---

## 3. 证据（指向具体位置）

> 仓库：https://github.com/twilight411/freshmanCourse-zyx （私有，协作者按课程要求邀请）。**注意：本周材料当前在工作区已完成、尚未 commit/push（仓库最新提交仍为 11-27 `36c8184`），提交前需按下表路径推送，否则链接打不开。**

| 证据 | 位置 |
|---|---|
| 第六阶段 42 题留出对照报告 + 冻结清单 + 逐题 EX | `RSI/audit/n3-query-memory/33-第六阶段Luna三卡留出对照.md`、`stage6_holdout_manifest.json`、`stage6_luna_holdout_ex_checked.json` |
| 第六阶段 54 题冻结外验 + 2 道改动查库证据 | `RSI/audit/n3-query-memory/34-第六阶段Luna三卡冻结外验.md`、`stage6_luna_frozen_confirmation_ex.json`、`stage6_luna_frozen_confirmation_changed_cases.json` |
| 53 题逐题审计与 8 类错题卡 | `RSI/audit/n3-query-memory/32-第六阶段53题逐题审计与错题卡.md` |
| gpt-6-luna 全量冻结归档（零生成重评分输入） | `RSI/audit/n3-query-memory/GPT-6-Luna_BIRD-Dev2024_1534.zip`（11-28） |
| 统一评测套件代码 | `benchmark/run_comparison.py`、`benchmark/llm_provider.py`、`benchmark/README.md` |
| deepseek-flash 配对对比表（965 可评分） | `benchmark/runs/whu-deepseek-v4-flash-dev500/comparison.md` / `comparison.json` |
| 四个 pilot 逐题评分 | `benchmark/runs/whu-deepseek-v4-flash-dev500/pilot_{schema_context,projection_pruning,deanchor_unresolved,evidence_formula}/scores.jsonl`；gpt-6-luna 侧 `benchmark/runs/gpt-6-luna-full/pilot_projection_pruning/scores.jsonl` |
| 论文投稿稿（8 页）与审校文档 | `paper/draft-2.1/main.pdf`（主结果见 `04_experiments.tex` 表 1/2）、`paper/draft-1.5/AUDIT_AND_LOGIC_CHAIN.md`；12-03 打包 `Claude outputs/GrainSQL-ACL-draft.zip` |
| BIRD train 蒸馏原料（69 训练库 9,428 对 → 196 τ1 模板 + 5,908 τ2 骨架） | `data/bird-train/`（12-01 就绪） |

---

## 4. 问题与风险

1. **本周代码尚未推送（最高优先级）**：`freshmanCourse-zyx` 最新提交停在 11-27，本周 `benchmark/`、`paper/`、`RSI/audit/` 证据均在工作区。不推送则评审无法打开，按课程规则等同未提交。补救：提交前按第 3 节路径 commit & push，并确认 5 位协作者邀请仍有效。
2. **错题卡泛化未成立（负结果）**：两轮留出/外验净增均为 0，且暴露 `D24-1279` 单位冲突误触发。原因：放行门槛过保守（42 题 0 放行）+ 卡片粒度过粗 + 证据门缺单位一致性检查。该负结果已写入论文动机（eager/硬规则不如按需去锚定），不作为增益宣称。
3. **dev500 子集上 MAC-SQL 名义领先 0.5pp（不显著）**：公共可评分 965 题上 GrainSQL 68.29% vs MAC 68.81%（p=0.7249）。全量 1,532 口径 GrainSQL 反超（69.04% vs 68.97%）。风险：若评审只看子集会误读，论文与本文均已分列口径；MAC-SQL 有 1 题 provider error 未补齐。
4. **证据公式审计收益极小（1→0）**：作为扩展机制保留并如实标注，未计入主增益。
5. **待支持**：无阻塞性外部依赖；若课程对论文篇幅/模板有要求，希望确认 ACL 8 页口径是否适用。

---

## 5. 下一步

1. **立即**：把本周代码与证据 commit/push 到 GitHub 仓库（结构： `benchmark/`、`paper/`、`experiments/round5_stage6/`、`data/bird-train` 的 manifest），并在本任务页提交仓库链接。
2. **论文**：按 ACL 投稿清单做最终检查（页数、引用、匿名性）；补 mac_sql 缺失 1 题；核对 BIRD 2025.11 重评分脚本入库。
3. **方法**：给证据门加单位一致性检查（修 `D24-1279` 类误触发）；错题卡从「放行修改」降级为「按需去锚定修复的触发器」重新验证留出增益。
4. **实验**：证据公式审计扩到全量；在留出新题上复测 eager vs on-demand 结论的稳健性。

---

## 6. AI 使用与核实

- **使用**：代码（评测套件、pilot 脚本、节点实现）与论文修订均有 AI 助手参与（编码代理 + 审校代理多轮「交付→审计→修订」，过程稿见 `RSI/audit/n3-query-memory/` 的 Codex 审计系列文档）；本文档由 AI 辅助起草。
- **核实**：所有成绩数字不采用 AI 自述，一律以确定性离线评分复算——冻结轨迹逐题 EX（BIRD 30s exact-set）、配对精确 McNemar、CRN 精确请求缓存消除采样噪声、SQLite 快照 SHA-256 校验、65 项单元测试（第 4 轮）与本文第 2 节逐条对照；负结果与回归（净增 0、1→0、误触发）均如实保留。

---

## 7. 复盘（挑战档）

**判断对的地方**
- 先冻结样本再调模型、两臂共享初稿的配对设计，使「净增 0」成为可信结论而非借口；若两组各自重跑 N4，±几题的噪声会淹没真实结论。
- 把 eager schema 元数据做成 942 题受控消融而不是凭直觉全量上线——结果它是负优化（22→27、+870 tokens/题），避免了一次「看起来显然该做」的退步。
- 所有 pilot 只读复用冻结上游、独立目录写 checkpoint，任何结论都可被第三方按 case_id 复算。

**走过的弯路**
- 错题卡先做「召回」后补「放行门槛」，顺序反了：42 题召回 32 题却 0 放行，等于检索做得再好也不产生价值。应先用制卡样本做放行率 sanity check，再投入留出验证。
- 证据门缺单位一致性维度，`D24-1279` 的「题面 percentage vs 公式 ×1.0」冲突直到外验才暴露；这类冲突本可在卡片设计阶段用反例集提前拦截。
- 一度用 dev500 子集口径讨论跨方法优劣，子集上 MAC-SQL 名义领先（不显著）险些误导读结论；教训是任何跨方法结论必须锚定全量 1,532 口径。

**可迁移的方法**
- 「冻结—配对—共享上游—精确 McNemar」的消融协议、CRN 请求缓存、「先证明不误伤、再谈增益」的验收顺序，与具体任务无关，可直接迁移到任何 LLM pipeline 的组件评估；「召回≠放行≠增益」的三段式拆账也适用于检索增强类系统的评估。
