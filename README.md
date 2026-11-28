# 朱雅轩｜Text-to-SQL 论文实验

新人培养计划 · 当前最新：第 4 轮（RSI 人工结构编排与查询记忆，2026-11-28）

---

## 本阶段（第 4 轮）：RSI 人工结构编排与查询记忆（BIRD Dev 2024）

### 对比方法表

![表 1 各来源数据集的对比方法与执行准确率](docs/assets/round4-tables/01-method-comparison.png)

在 BIRD Dev 2024 上，本地 DeepSeek Flash 直接生成得到 966/1,534（62.97%），完整 N0 + BM25 工作流得到 983/1,534（64.08%）。两者采用同一套本地精确结果集评分。表中的本地 BIRD Qwen 数据使用官方评估器，HARE 使用派生任务，读数需结合各自行的测试集和评测口径。

### 当前 LLM 自主编排方法和进度

- **已实现**　人工固定 N1–N6 结构，LLM 在节点内解析题意和生成候选 SQL，现有程序执行表值探查、规则检索、SQL 校验、只读执行和 EX 比对。平台的案例页能按同一流程回放 Spider 2.0-Lite、BIRD 和 BEAVER 的固定 SQL。
- **已验证**　BIRD Dev 2024 上，人工工作流关闭旧 N3 得到 1,016/1,534，开启旧 N3 得到 1,032/1,534。固定 N1/N2 的 115 题配对中，旧 N3 修复了原错的 17/107 题（15.89%），90 题仍错，原对的 8 题中有 2 题回归。BM25 十题影子对照由 6/10 降至 5/10。全量更换为 N0 + BM25 后比旧 N3 少 49 题，其中查到 13 道原本可得分的首条 SQL 被 N0 输出硬锁误拦。同一轮也重跑了 N1/N2 并调整了生成模板。 [阶段主报告](experiments/round4_rsi_orchestration/汇总.md)
- **自主编排方案**　让 LLM 根据题目、表关系和实库探查证据输出类型化 DAG。算子包括 Scan、Filter、Join、Aggregate、Having 和 Project，每步标明数据粒度、过滤作用域及输出列。计划用确定性程序校验 DAG 与算子契约、编译 SQL，再执行只读查询。当前完成了方案设计、固定流程和可复用的查询校验组件，DAG 生成与编译的端到端实现和独立留出集评测尚待完成。
- **人工介入**　由人确认分母、实体归属和并列等业务口径，裁决题面与参考结果的冲突，审批可能拒绝正确 SQL 的硬规则，并在冻结切分上设计留出题与边界反例。下一阶段在同库新题上固定数据、证据和评分器，只切换编排生成方式，报告 DAG 合法率、EX 净变化、回归率。 [自主编排设计](experiments/round4_rsi_orchestration/汇总.md#6-下一阶段设想去人工化的受约束-llm-自主编排挑战档)

### 问题清单

[**第四轮问题清单**](experiments/round4_rsi_orchestration/cases/README.md) 收录 Spider 2.0-Lite 典型 3 题、BIRD 无歧义错题 36 题和 BEAVER 典型 10 题。每题都有调整后的前端和后端 JSON、修订前后三路查询结果及原因。清单也汇总了选中案例的修复率、独立对照中的失败项、AI 使用与核验方式，末尾附三个数据集各一张平台实跑截图。

### 其余 LaTeX 实验表

下列六张图来自同一版 `population_memory.pdf` 的表 2–7。

![表 2 工作流模块演化](docs/assets/round4-tables/02-workflow-modules.png)

![表 3 BIRD 模块消融](docs/assets/round4-tables/03-ablation.png)

![表 4 配对诊断](docs/assets/round4-tables/04-paired-diagnostics.png)

![表 5 BIRD 本地基线明细](docs/assets/round4-tables/05-bird-baselines.png)

![表 6 Spider 本地基线明细](docs/assets/round4-tables/06-spider-baselines.png)

![表 7 BEAVER 本地基线明细](docs/assets/round4-tables/07-beaver-baselines.png)

### 源码与启动说明

#### 分仓库提交

- **我的后端项目**　[rsi-data-spring-boot](https://github.com/twilight411/rsi-data-spring-boot)
- **我的前端项目**　[rsi-data-platform](https://github.com/twilight411/rsi-data-platform)
- **我的前端编排框架**　[rsi-data-visual](https://github.com/twilight411/rsi-data-visual)
- **我的后端 RSI 编排框架**　[rsi-flow](https://github.com/twilight411/rsi-flow)

前端编排框架适配了 Memory 流程加载、画布快照和平台通信。后端编排框架加入长输入路由、证据抽取和 Java 引擎测试。每个分仓库的首页都有本地运行或构建验证命令。

#### 运行与复现

- **前端实况**　[运行截图与工作流源码](docs/第4轮前端实况与工作流源码.md)
- **复现与目录**　[实验源码与复现说明](experiments/round4_rsi_orchestration/README.md) · [阶段主报告](experiments/round4_rsi_orchestration/汇总.md)

---

## 历史阶段（第 3 轮 · 2026-11-19）：数据集与基线评测

### 数据集工作

整理 BIRD、Spider 2.0 和 BEAVER 的版本、数据组、数据库与评测环境，运行 DeepSeek 和 Qwen 基线，保存逐题 SQL、执行结果和评分。按数据组、方言、模型和运行设置汇总实验覆盖，核查失分与评分异常。

### 第 3 轮结果

![BIRD 完整与修订 Dev、Mini-Dev 三方言，Spider 2.0 Lite 和 DBT，以及 BEAVER 分组阶段结果三线表](reports/results_20261119.png)

[HTML 表格](reports/results_20261119.html) · [CSV](reports/results_20261119.csv) · [LaTeX booktabs](reports/results_20261119_booktabs.tex) · [第三轮实验分析](reports/round3_experiment_report.md)

### 复现入口

- [基线脚本与复现条件](experiments/round3/README.md)
- [RSI Flow 结构验证](experiments/rsi-flow/README.md)
- [BIRD Mini-Dev 固定输出与复现](docs/reproduce.md)
- [数据来源与版本](data/PROVENANCE.md)

```bash
python scripts/verify_results.py
```
