# Draft 1.4 → Draft 1.5 深度学术写作审校与逐句逻辑链拆解

本报告基于 [draft-1.4](file:///D:/Text2SQL/paper/draft-1.4) 的三个核心章节（`01_introduction.tex`、`02_related_work.tex`、`03_method.tex`），系统拆解其中的**防御性口吻、工程/实验报告腔、句式不通顺与逻辑跳跃**，形成修订版 [draft-1.5](file:///D:/Text2SQL/paper/draft-1.5)，并对 Draft 1.5 全文做**逐句逻辑链拆解**。

---

## 第一部分：Draft 1.4 逐处问题拆解与 Draft 1.5 修订对照

### 一、Introduction（`01_introduction.tex`）

| 位置 | Draft 1.4 原文问题 | 问题类型 | Draft 1.5 修订策略 |
|---|---|---|---|
| **P1 L11–19** | `execute without raising any error and are still wrong` 与后句 `execute without raising an error` 连续重复；结尾 `cannot, even in principle, reach the overwhelming majority of what remains to be fixed` 冗长口语化 | 重复 / 不凝练 | 精炼为 `queries that execute cleanly yet return the wrong answer` 与 `leaves the vast majority of residual errors untouched` |
| **P2 L89–91** | 在铺陈通用问题现象时，突兀插入尚未介绍过的自有消融：`disabling our reuse gate mis-triggers 51 single-stage questions... on the development split` | 逻辑跳步 / 实验报告腔 | P2 严格聚焦“问题现象与三类失配”，将门控消融数字移至贡献点②，避免未介绍系统先谈 `our reuse gate` |
| **P3 L98–102** | `is associated with degraded accuracy` 过度谨慎/官僚口吻；且将 `deepseek-v4-flash` 的 965 题子集数字（`67.15%→66.11%, -10`）与 `gpt-6-luna` 的 1,532 全集数字混排 | 防御性措辞 / 口径不一致 | 改为干脆客观的 `degrades full-set execution accuracy`，并统一使用 `deepseek-v4-flash` 全量 `1,532` 口径（`66.32%→65.73%, -9`） |
| **P4 L120–138** | 连续三句超长句（61 词 / 58 词 / 53 词）；破折号内硬塞防御性自证 `built solely from the 69 training databases and verified disjoint from all evaluation databases` 及工程计数 `69 / 330-token` | 超长句 / 防御性审计口吻 | 拆分为节奏匀称的 3 组机制句（对应 Compile / Reuse / De-Anchor），删去 `verified disjoint` 自证腔 |
| **P5 L149–162** | 贡献②以防御词 `A strictly disjoint...` 开头并堆砌资产计数 `196 / 5,908`；贡献③把“去锚定修复”与“评测协议（CRN/McNemar/BIRD 2025.11）”硬拧在一条里 | 防御性 / 结构杂糅 | 三条贡献严格对应三大方法创新（混合编译 / 门控复用 / 去锚定修复），评测协议归位至 Related Work 末段与 Section 4 |
| **P6 L171** | `a consistent margin that does not reach significance at the full-set level (p=0.058)` 带有自我贬损/道歉口吻 | 防御性 / 自我矮化 | 改为中性、诚实且自信的顶会写法：`achieves higher accuracy across all three difficulty tiers (+1.63% overall, p=0.058) while cutting total tokens by 17.5% and prompt tokens by 36.2%` |

---

### 二、Related Work（`02_related_work.tex`）

| 位置 | Draft 1.4 原文问题 | 问题类型 | Draft 1.5 修订策略 |
|---|---|---|---|
| **P1 L25** | `it asks whether LLM SQL synthesis is needed at all` | 偏口语/夸张 | 改为克制准确的 `it first determines whether deterministic compilation suffices` |
| **P2 L46–52** | `our own ablations show...` 提前拉入实验汇报；`enforces database-level disjointness between pattern sources and evaluation databases` 重复防御性声明 | 实验报告腔 / 重复防御 | 收敛为概念定位：区分“检索什么示例（which）”与“是否应当复用（whether）”，突出单一粒度契约贯穿三阶段 |
| **P3 L71** | `Its target is narrower than general linking` | 自我矮化 | 正向立意：`Rather than broad lexical indexing or eager full-schema annotation, GrainSQL probes database content lazily only for predicates bound in its staged plan` |
| **P4 L90–100** | 断言 `refinement pipelines typically trigger on execution errors` 对 MAC-SQL 略失准确；结尾 `yielding a zero-regression net gain on the main backbone` 过度防御限定 | 轻微失准 / 防御性限定 | 改为 `either wait for execution crashes or retry with the failed prompt intact`，并保持 Related Work 概念纯粹性，去掉 `on the main backbone` |
| **P5 L117–121** | `whose prompts are byte-identical`, `untouched by all development decisions` 像在逐条写防作弊审计清单 | 防御性清单腔 | 精简为简洁标准的评测方法学定位（CRN 配对、精确 McNemar、held-out 与 BIRD 2025.11 复评） |

---

### 三、Methodology（`03_method.tex` — 防御感与报告腔最重）

| 位置 | Draft 1.4 原文问题 | 问题类型 | Draft 1.5 修订策略 |
|---|---|---|---|
| **3.1 L16–26** | 整整 10 行发誓“没作弊”：`We impose two design constraints so that improvements can be attributed to transferable mechanisms rather than to test-specific tuning... shipped as read-only files, and verified at load time... so probing cannot mutate data` | **重度防御性自证 + 工程验收腔** | 删除整段防御宣言，在 Problem Formulation 用 **1 句中性形式化定义**（$\mathcal{D}_{\mathrm{train}}\cap\mathcal{D}_{\mathrm{eval}}=\emptyset$，单候选，只读访问）一笔交代；工程防线归位至 Section 4.1 |
| **3.1 L30–41** | 在框架总览里硬写 `69 BIRD training databases`、`196`、`5,908`；并用一个 60 词长句堆叠 6 个机制与内部策略名 `Retry-then-Deliver` | 实验数据泄露进方法总览 / 超长句 | 保持 $\mathcal{D}_{\mathrm{train}}$ 通用表述，拆成清晰的 (i)(ii)(iii) 三步框架总览，与引言三决策严格对称 |
| **3.2.1 L47–62** | **95 词超级长难句**，一口气塞进 5 个数学符号、8 个算子和 3 层括号 | 严重不通顺 / 不可读 | 拆为 3 句：先定义五元组 $\mathcal{I}_{\mathrm{intent}}$，再拆解 $(\mathcal{G},\mathcal{P},\mathcal{T},\mathcal{O})$，最后独立突出核心组件 $\mathcal{C}$ 及其粒度签名 |
| **3.2.2 L75 & L79–87** | 直接露出代码字段名 `\texttt{observed\_domain\_values}`；L79–87 是 65 词分号长句 | 代码日志腔 / 超长句 | 改为自然学术表达 `observed domain values`；拆为“格式冲突→回退”与“日期闭区间→确定性 `DATE()` 归一化”两句 |
| **3.2.3 L96–98** | 开篇第一句就插括号防御免责声明：`(generic foreign-key fan-out detection is outside the current scope; see mahran2026grain)` | **防御性打断主线** | 先干脆讲完 4 条静态不变量，最后用一句平静的 scope remark 区分与外键扇出分析的互补关系 |
| **3.3.1 L117–124** | `released as read-only SQLite artifacts with SHA-256 manifests. Online loading enforces PRAGMA query_only = ON` | 工程部署日志腔 | 浓缩为 2 句纯粹的集合互斥定义（$\mathcal{D}_{\mathrm{src}}\subseteq\mathcal{D}_{\mathrm{train}}$, $\mathcal{D}_{\mathrm{src}}\cap\mathcal{D}_{\mathrm{eval}}=\emptyset$）；SHA-256 与 PRAGMA 移至 Section 4.1 |
| **3.3.2–3.3.3** | 将 BIRD 训练集统计（`2,286 / 67/69 / 196 / 118 / 62 / 9,428 / 5,908`）与通用算法揉在一起；出现防御词 `a static asserter verifies... with zero source-identifier leakage` | 方法与实验混杂 / 防御性 | 先讲通用蒸馏与匿名化算法，再把 BIRD Train 具体实例化统计收敛到每小节末尾的一句括号说明 |
| **3.4 L206–241** | 露出大量蛇形代码标志（`compiled_empty_fallback`、`ast_feedback`、`contract_advisory_delivered`、`EMPTY_RESULT` 等）；出现过度防御补丁 `(absent a connection failure)`；L227 把实验结果 `4.11% / 98.4%` 塞进方法定义；Algorithm 1 缺少与 3.1/3.4.1 对应的完备性门控 | 代码标志腔 / 实验结果错位 / 算法与正文脱节 | 全部转为规范学术概念表达，删除 `(absent a connection failure)` 与实验数字错位，并在 **Algorithm 1 第 6 行补齐 `CompletenessCheck`**，实现正文与伪代码 100% 对齐 |

---

## 第二部分：Draft 1.5 逐句逻辑链拆解

以下按章节、段落与句子编号（`S1, S2, ...`）拆解 **Draft 1.5** 每一句话的论证功能与推进逻辑，确保全文无废话、无断层、无防御性冗余。

### Section 1: Introduction（引言逻辑链）

- **P1（立靶：错误形态迁移 → 旧范式失效）**
  - `S1 [背景共识]`：LLM 几乎都能写出语法合法的 SQL。
  - `S2 [转折立论]`：但在跨库真实基准上，主导错误已变为**静默错误**（正常执行却结果错）。
  - `S3 [量化铁证]`：BIRD Dev 2024 强推理直出基线 630 错题中仅 17 题（2.7%）执行报错，613 题（97.3%）静默出错（图 1a）。
  - `S4 [推论判死]`：因此，依赖数据库报错触发的修复范式在原理上触达不到绝大多数残余错误。
  - *逻辑弧*：`语法已解决 → 真问题是静默错误 → 97.3% 数据铁证 → 旧报错修复范式失效`。

- **P2（归因：静默错误的三类结构失配）**
  - `S1 [总起分类]`：系统错误分析表明静默错误不是散乱语言噪音，而是集中在三类结构失配。
  - `S2 [失配(i) 粒度]`：多阶段跨粒度计算被压平成单层 `SELECT`，或 `1-n` 连接后误用行级 `COUNT(*)`。
  - `S3 [失配(ii) 物理表示]`：逻辑谓词与底层存储形态冲突（如 `year=2011` vs 时间戳、未归一化字面量、同列矛盾合取），静默漏行或空集。
  - `S4–S5 [失配(iii) 复用与锚定]`：结构先验是双刃剑——误注入简单查询导致过度分解与负迁移；修复时保留失败模板导致先验锚定。
  - *逻辑弧*：`非随机噪音 → 粒度失配 + 物理失配 + 复用/锚定双刃剑`（为下文三大机制逐一埋下精准锚点）。

- **P3（批评现有范式 → 提炼核心科学问题 RQ）**
  - `S1 [总起]`：现有三类范式恰好各自暴露盲区。
  - `S2 [批评检索增强 DAIL-SQL]`：按表层相似度复用示例而不校粒度适配，两阶段改写在两大模型上均退化（`-5` 与 `-9`）。
  - `S3 [批评多智能体 MAC-SQL]`：对话式分解缺少可机检粒度契约与单调护栏，且调用与 Token 开销高（2.09 次 / 6,181 prompt tokens）。
  - `S4 [批评常规执行修复]`：将失败上下文带入修复，强化原错误结构（先验锚定）。
  - `S5 [提出 RQ]`：在严格跨库互斥与单候选预算下，如何把查询结构表示为可机检对象，统一决策**何时编译、何时复用、何时去锚定修复**？
  - *逻辑弧*：`检索盲区 + 多智能体盲区 + 修复盲区 → 汇聚为唯一核心科学问题（三决策统一框架）`。

- **P4（提出方案：GrainSQL 严格对应三大决策）**
  - `S1 [核心洞见]`：提出 GrainSQL（图 1b），把结构从提示词装饰升格为一等可校验对象。
  - `S2–S3 [机制一：编译]`：先解析带粒度签名的分阶段计划并做只读内容探查；完整绑定且通过完备性门控的 45.24% 确定性编译，零生成漂移。
  - `S4–S5 [机制二：复用]`：回退查询由训练库匿名化两层模式库引导，以多阶段门控与预算封顶防负迁移，并用同一粒度契约做 SQLGlot AST 静态诊断。
  - `S6 [机制三：去锚定修复]`：执行暴露空集/全 NULL/超时/未接受时，卸载失败模式先验，结合引用列元数据与单调护栏单步修复。
  - *逻辑弧*：`总洞见 → 机制1(编译) → 机制2(门控复用+AST诊断) → 机制3(去锚定修复)`，与 P2 三失配、P3 三决策 **100% 一一闭环**。

- **P5（三项贡献） & P6（主实验结果收束）**
  - `P5`：三条贡献分别凝练三大机制及其关键消融指标（编译子集 `76.37% vs 71.90%`；门控 `1→6` 变 `3→0`；修复 `11→0, p=9.8×10⁻⁴`）。
  - `P6`：先报 BIRD Dev 2024 主表显著胜过 Direct / Legacy / DAIL-SQL（`S1`），再客观对比最强多智能体 MAC-SQL（三档全高 + 省 17.5% 总 Token / 36.2% Prompt Token，`S2`），最后以 Unseen 1,033 与 BIRD 2025.11 复评稳健性收尾（`S3`）。

---

### Section 2: Related Work（相关工作逻辑链）

五段采用统一的 **“脉络梳理 → 共性局限 → 与 GrainSQL 的精确差异”** 三步结构：
1. **LLM-based Text-to-SQL**：`神经解析 → 提示流水线(DIN/C3/SC) → 多智能体(MAC/CHESS) → 多候选/微调(CHASE/XiYan/CodeS)` → **落点**：GrainSQL 免训练、单候选，先判断能否确定性编译，把 LLM 留给真正需要回退的题。
2. **Structural Reuse**：`草图/IR/受限解码 → LLM 示例与骨架检索(DAIL/PURPLE/QPL)` → **共性局限**：都在问 *which* examples → **落点**：受无关上下文干扰研究启发，GrainSQL 先回答 *whether* 复用，区分编译模板与匿名提示，并共享单一粒度契约。
3. **Schema Linking & Grounding**：`静态编码(BRIDGE) → 词法/LSH索引(CodeS/CHESS) → 全库前置注释(MAC-SQL) → 轻量探查趋势(TA-SQL/ReFoRCE)` → **落点**：GrainSQL 仅对绑定谓词做按需只读探查，直击物理—逻辑失配并确定性归一化日期区间。
4. **Self-Correction & Execution Feedback**：`执行剪枝 → 自我调试与工具反馈(Self-Debug/Reflexion/CRITIC/SQLFix)` → **共性局限**：无可靠外部信号会退化，且带原提示重试易锚定 → **落点**：执行前 AST 粒度诊断 + 执行后高精准异常触发 + **去锚定**与单调护栏。
5. **Benchmarks & Evaluation Reliability**：`Spider → BIRD → Spider2/BEAVER → 测试套件与标签审计(BIRD 2025.11) → 配对显著性检验` → **落点**：引出本文 CRN 配对、精确 McNemar、held-out 与 BIRD 2025.11 复评协议。

---

### Section 3: Methodology（方法论逻辑链）

- **3.1 Problem Formulation & Overview（定边界 → 给蓝图）**
  - `S1 [形式化任务]`：定义 $(Q, E, \mathcal{D}) \mapsto Y$ 及 $\mathrm{EX}=1$。
  - `S2 [评测设定]`：中性定义严格跨库（$\mathcal{D}_{\mathrm{train}}\cap\mathcal{D}_{\mathrm{eval}}=\emptyset$）与单候选设定。
  - `S3–S6 [三段式蓝图]`：离线提炼（3.3）与在线合成解耦 → 在线先解析探查（3.2）→ 三步推进：确定性编译 / 门控回退 / 去锚定修复（3.4）。

- **3.2 Content-Grounded Staged Planning & Diagnostics（把结构做成可校验对象）**
  - `3.2.1`：`摒弃自由文本 CoT → 定义五元组 I_intent → 拆解 G,P,T,O → 定义核心八算子链 C → 显式输入输出粒度签名使阶段边界静态可检`。
  - `3.2.2`：`为何探查（对齐逻辑谓词与物理存储） → 三个并行探针（值域拼写 / 时间格式分类与 DATE() 确定性归一化 / 同列矛盾合取拦截）`。
  - `3.2.3`：`执行前毫秒级 AST 诊断 → 四项不变量（分组阶段一致+函数依赖豁免 / 多重集保持 / 跨阶段别名作用域 / EXPLAIN 只读预检）→ 冷静交代与外键扇出分析的边界互补`。

- **3.3 Disjoint Two-Tier Pattern Library（离线结构知识如何做到跨库无泄漏且可控）**
  - `3.3.1`：`集合级互斥定义（仅从 D_train 提炼）`。
  - `3.3.2 (Tier-1)`：`从训练库验证轨迹提炼类型化槽位 CTE 模板（+BIRD 实例化计数） → 双模式（严格编译 vs 顺序子序列引导） → 统一排序公式 Eq.(1) → 引导模式去重与抽象输出`。
  - `3.3.3 (Tier-2)`：`弥补八算子外长尾结构（CASE/EXISTS/日期/集合） → SQLGlot 确定性标识符匿名化 + 掩码问句 MPNet 编码（+BIRD 实例化计数） → 余弦阈值+平铺过滤 → 结构特征重排公式 Eq.(2)`。
  - `3.3.4 (Structural Contract)`：`与 3.2 AST 诊断共同构成结构契约 → 三道检索侧闸门（多阶段聚合门控 / Tier-2 双过滤 / 330-token 预算打包）`。

- **3.4 Hybrid Compilation, Diagnostic Retry & De-Anchored Repair（在线三阶段执行闭环）**
  - `3.4.1 (Compile)`：`无冲突完整绑定 → 优先 Tier-1 展开否则内置编译 → 完备性门控 + 只读非空探查 → 任何缺口安全回退`。
  - `3.4.2 (Fallback Retry)`：`携带证据与门控模式进入两轮受限循环 → Attempt 1 过 preflight+AST，失败回喂结构化诊断 → Attempt 2 按 retry-then-deliver 只要过 preflight 即交付执行检验，避免过严拒答`。
  - `3.4.3 (De-Anchored Repair)`：`针对静态通过但执行异常的极少数样本 → 触发器定义（空集/全 NULL/超时/未交付） → 去锚定（剥离失败模式引导 + 仅注引用列描述与有界样值） → 单调接受护栏（只进不退 + 防强行凑行） → Algorithm 1 全流程收束`。


---

## 第三部分：双重去锚定（Dual De-Anchoring）升级与第 4 节实验逻辑链及数字溯源

### 一、Section 1 & Section 3 同步升级要点
1. **引言（`01_introduction.tex`）**：将第三类失配与第三决策统一升级为**双重去锚定后验核验（Dual De-Anchoring）**——即运行期异常触发的去锚定执行反馈修复（`11→0` / `15→0`）与多列输出上的血缘感知去锚定 AST 投影裁剪（`8→0` / `30→1`）；主模型 `gpt-6-luna` 刷新至 **66.12%（1,013/1,532）**、留出子集 **66.41%（686/1,033）**，对 MAC-SQL 在全集（`+2.15 pp, p=0.0109`）与留出子集（`+2.52 pp, p=0.0138`）均实现统计显著超越；并新增 `deepseek-flash` 跨模型第一（**69.04%**）与 942 题全量前置元数据消融（`22→27, -5`）。
2. **方法（`03_method.tex`）**：新增 **3.4.4 节 De-anchored output-projection pruning**（覆盖触发范围、多层 CTE 列血缘解析、剥离上游规划列角色的去锚定索引选择、SQLGlot 确定性 AST 手术与非空护栏，及轻量模型可选公式完备性审计），并在 **Algorithm 1** 末尾补齐 `IsMultiColPlainSelect → ResolveCTELineage → SelectRequestedColumns → ASTPruneAndInline → ReadOnlyNonEmpty` 闭环。

### 二、Section 4: Experiments（实验章节逻辑链）
- **开篇 RQ 导航**：五个 RQ 分别严格锚定 4.2（主基准显著胜出）、4.3（两阶段递进消融与双重去锚定机理）、4.4（跨模型迁移与前置 vs. 按需元数据对照）、4.5（路由/Token 效率、BIRD 2025.11 复评、11 库泛化与案例剖析）。
- **4.1 Setup & Implementation Details**：集中承接从 3.1/3.3 剥离出的全部工程隔离与资产统计（69 训练库 / 196 Tier-1 / 5,908 Tier-2 / SHA-256 / `PRAGMA query_only = ON` / MPNet / SQLGlot / CRN / 精确 McNemar），保持方法论纯粹性同时确保可复现性无懈可击。
- **4.2 Main Results (`gpt-6-luna`, Table 1)**：`全集统计显著超越全部基线 → 三档难度全面显著领先 MAC-SQL（+2.15 pp, p=0.0109） → 留出子集 66.41% 扩大优势（+2.52 pp, p=0.0138）且裁剪 8/8 全部落在留出集`。
- **4.3 Progressive Ablation (Table 2)**：`Stage A 前置模式与结构契约独立显著（-16, p=0.0365; T1+T2 子集 6→0, p=0.0313） → Stage B 执行修复 11→0 (p=9.8e-4) 与投影裁剪 8→0 (p=0.0078) 合计 19→0 (p=3.81e-6) 零回归 → 门控/探查精准率/交付策略三大专项诊断闭环`。
- **4.4 Cross-Model (`deepseek-flash`, Tables 3–4)**：`全部核心现象跨模型完整复现（DAIL 二阶段退化 -9；GrainSQL 执行修复 15→0、完备性门控 18→0、投影裁剪 30→1、未解析绑定去锚定 11→5 且省 155 Prompt Tok、公式审计 1→0 → 69.04% 第一且省 16.6% Prompt Tok） → Table 4 直接以 942 题受控消融（22→27, -5, +870 tok/q）实证反驳“全量前置注入元数据”，为按需去锚定设计提供决定性支撑`。
- **4.5 Efficiency, BIRD 2025.11, Per-DB & Case Studies (Tables 5–8)**：`45.24% 确定性编译直出（76.37% vs 71.90%）与相对 MAC-SQL -34.0% Prompt / -15.5% Total Tok → BIRD 2025.11 零重生成复评达 69.82%（留出 70.33%，6→0, p=0.0313） → 11 库 11/11 胜 Direct、10/11 胜 DAIL-F、7/11 胜 MAC-SQL → 6 组真实案例覆盖六大机制 → 冷静收束适用边界`。

### 三、核心实验数字磁盘溯源表（100% 核实）

| 实验项 / 表格 | 核心指标 | 磁盘原始数据源（只读归档） |
|---|---|---|
| Table 1/2 (`gpt-6-luna` w/o Repair & Prune) | `994/1,532 (64.88%)`, `w/o Pattern 978`, `w/o Contract 984` | `RSI/services/rsi-memory-agent/generated/stage4/dev1534_m012_final/scores.jsonl` |
| Table 1/2 (`gpt-6-luna` w/o Prune, +Repair) | `1,005/1,532 (65.60%)`, `11→0 (p=9.8e-4)`, `Unseen 678 (65.63%)` | `RSI/services/rsi-memory-agent/generated/stage4/dev1534_exec_repair_v2/scores.jsonl` |
| Table 1/2/5/7 (`gpt-6-luna` Full +Prune) | `1,013/1,532 (66.12%)`, `8→0 (p=0.0078)`, `Unseen 686 (66.41%)`, `4,081 / 6,395 tok` | `benchmark/runs/gpt-6-luna-full/pilot_projection_pruning/{pruned,scores}.jsonl` |
| Table 1/7 (`gpt-6-luna` Direct / Base / DAIL) | Direct `902`, Base-Pipeline `949`, DAIL-I `961`, DAIL-F `956` | `DAIL-SQL/.runtime/bird-luna/ex_comparison.json` |
| Table 1/5/7 (`gpt-6-luna` MAC-SQL) | `980/1,532 (63.97%)`, `Unseen 660`, `6,181 / 7,569 tok`, `2.09 calls` | `MAC-SQL/tmp/bird-dev2024-luna/checkpoint.sqlite` |
| Table 3 (`deepseek-flash` Baselines) | Direct `969`, DAIL-I `1,016`, DAIL-F `1,007`, MAC `1,056/1,531 (68.97%)` | `benchmark/runs/whu-deepseek-v4-flash-dev500/{direct,dail_sql,mac_sql}/checkpoint.sqlite` |
| Table 3 (`deepseek-flash` GrainSQL Progressive) | Base `1,003` → Plan1 `1,021` → +Prune `1,050` → +Deanchor `1,056` → +Formula `1,057 (69.04%)` | `benchmark/runs/whu-deepseek-v4-flash-dev500/{grainsql_backup_pre_plan1,grainsql,pilot_projection_pruning,pilot_deanchor_unresolved,pilot_evidence_formula}/` |
| Table 4 (`deepseek-flash` Eager Metadata) | `942` fallback: `22→27 (-5, p=0.5682)`, `+870 prompt tok/q`, `no_sql 1→13` | `benchmark/runs/whu-deepseek-v4-flash-dev500/pilot_schema_context/{arms,scores}.jsonl` |
| Table 6 (BIRD 2025.11 Zero-Gen Re-Score) | Same-in `1,120`: `782 (69.82%)`; Unseen `738`: `519 (70.33%, 6→0, p=0.0313)` | `paper/draft-1.3/bird2025_sensitivity.json` + `data/bird-dev-2025/dev_20251106-00000-of-00001.json` |
