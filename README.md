# 朱雅轩｜Text-to-SQL 论文实验

新人培养计划 · 当前最新：第 4 轮（RSI 人工结构编排与查询记忆，2026-11-26）

---

## 本阶段（第 4 轮）：RSI 人工结构编排与查询记忆（BIRD Dev 2024）

在 `rsi-data-platform` 及其配套 Java / Visual / Python 执行栈上完成 `N1 → N6` 人工结构编排、两代查询记忆机制（范围恢复规则 + 双库隔离 BM25 影子架构）及 N0 意图守卫探索，并给出 BIRD Dev 2024 的受控开关对照、负结果拆因与下一阶段去人工化受约束 DAG 方案。

- **独立仓库**：[Spring Boot 与案例服务](https://github.com/twilight411/rsi-data-spring-boot) · [Next.js 前端](https://github.com/twilight411/rsi-data-platform) · [前端编排画布](https://github.com/twilight411/rsi-data-visual) · [Java 流程编排](https://github.com/twilight411/rsi-flow)
- **当前前端实况**：[运行截图与工作流源码](docs/第4轮前端实况与工作流源码.md)
- **BIRD 36 题与 BEAVER 10 题工作流案例**：[前后端配置、实际运行与逐题解释](experiments/round4_rsi_orchestration/cases/README.md)
- **阶段验收主报告（面向评审优先阅读）**：[experiments/round4_rsi_orchestration/汇总.md](experiments/round4_rsi_orchestration/汇总.md)（索引页：[reports/round4_bird_orchestration_summary.md](reports/round4_bird_orchestration_summary.md)）
- **源代码统计、目录导航与复现说明**：[experiments/round4_rsi_orchestration/README.md](experiments/round4_rsi_orchestration/README.md)
- **自研/适配源码规模**：83 个源码文件（19,324 行）+ 4 个节点提示词模板 + 8 个编排/规则 JSON + 11 个轻量化复现与浏览器实测证据文件
- **核心结果与负结果并列**：
  - 115 题旧 N3 受控开关配对（同冻结 `N1/N2`）：**8/115 (6.96%) → 23/115 (20.00%)**，17 题 `0→1`、2 题 `1→0` 回归；报告完整展示 **12 道可核验回归题**（覆盖 7 库 8 规则，含 `D24-1013`/`D24-1015` N4 硬拦重试铁证，并明确剔除 `D24-1009`/`D24-1075` 非规则投影精简）。
  - 全量 1,534 题旧 N3 开关：**1016/1534 → 1032/1534**（基线直接生成 966/1534）。
  - 负结果如实披露：BM25 十题影子实验 `6/10 → 5/10`（0 新增 EX）；N0+BM25 全量回放 `1032/1534 → 983/1534`（已定位 13 题 N0 输出硬锁误拦并完成 15/15 离线释放回放验证）；Luna 审计定位 `D24-1480` 规则越界误拦反例。
- **开箱即跑单元测试（53 项纯离线单测全部通过，无需 BIRD `.sqlite` 数据库与外部 API Key，仅需 `sqlglot`；挂载本地 BIRD Dev 快照后完整 65 项全过）**：

```bash
PYTHONPATH=experiments/round4_rsi_orchestration/services/rsi-memory-agent \
  python -m unittest test_n2_value_discovery test_n3_query_memory test_n4_binding_guard test_n4_recovery_checks test_n0_experiment.TestN0GuardAndConstraints test_n0_experiment.TestN0PipelineAndNodeFlow.test_stage_whitelist_on_handler_for -v
```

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
