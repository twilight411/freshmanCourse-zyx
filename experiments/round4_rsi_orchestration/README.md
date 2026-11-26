# RSI-Data-Platform 人工结构编排与查询记忆（BIRD Dev 2024 阶段提交）

本目录（`submit-2`）收录「在 `rsi-data-platform` 上完成人工结构编排 + 查询记忆（N3）+ 证据/AST 守卫，并修复 BIRD Dev 2024 至少 10 个具体问题」阶段的全部自研与适配源代码、编排定义、规则库、自动化单元测试及可复现实验证据。

> **建议评审先读**：面向科研与工程复核的完整验收报告见 **[汇总.md](汇总.md)**（包含一页结论、任务档位逐条对照、12 道题前后 SQL 与执行结果、查询记忆闭环设计、全部负结果与回归拆因，以及下一阶段受约束 DAG 自主编排方案）。

---

## 1. 提交源代码与资产统计

本提交目录已做去重与脱敏处理（不含 `node_modules`、`.runtime` 二进制依赖、临时大日志、API Key 或 Maven 私服凭据），总计 **126 个文件（约 4.5 MB）**，其中**本人自研/适配源码文件 83 个（19,324 行）**（另随仓保留上游内置运行时 `rsi-data-platform/node_horsecoder/@horsecoder/flow` 共 12 文件 / 36 KB，仅用于保证 Node 驱动与集成测试开箱可调，不计入本人代码量）：

| 目录 | 文件数 | 自研/适配代码文件数 | 自研/适配代码行数 (LOC) | 角色与职责说明 |
| --- | ---: | ---: | ---: | --- |
| `services/rsi-memory-agent/` | 56 | 56 | 15,281 | Python 核心节点（N0/N2/N3/N4/N5/评分）、查询记忆双库存储与 BM25 运行时、Node `@horsecoder/flow` 批量驱动、Java 桥接服务、对照回放脚本与 **7 个单测文件（53 项离线单测开箱即过，挂载本地 BIRD 快照后 65 项全过）** |
| `rsi-data-platform/` | 37 | 18 | 3,345 | 本次**新增与修改**的 Next.js 前端源码、编排图定义（`flows_my.ts`、`query_memory_lab_graph.json`、`n0_experiment_graph.json`）、可视化画布 `/memory-flow`、Java 对照页 `/dev-examples-bird`、静态对照查看页 `/query-memory-lab` 与冻结报告 JSON（另含上游内置 `@horsecoder/flow` 12 文件） |
| `rsi-data-spring-boot/` | 5 | 4 | 448 | Spring Boot 本地 BIRD 查询接口与基于 `FlowEngine` 的 `FLOW_RSI_N1_N6` 后端编排实现（4 个 Java 文件 + 1 个流程定义 JSON） |
| `rsi-data-visual/` | 2 | 1 | 122 | `@horsecoder/visual-core` 可视化编排器与父窗口的 `postMessage` 双向同步适配 |
| `scripts/` | 4 | 4 | 128 | 本地环境初始化、可视化演示打包与后端启动脚本 |
| `prompts/` | 4 | 0 | — | N0 / N1 (v2, v3) / N2 阶段提示词模板原文 |
| `memory_registry/` | 5 | 0 | — | 查询记忆规则集（旧 N3 恢复规则、新版 BM25 白名单规则、隔离审计引用） |
| `evidence/` | 11 | 0 | — | 115 题官方评分、关/开 N3 完整轨迹、Java+浏览器双臂实测轨迹与 2 张截图、4 份单项审计报告、本地依赖与启动清单 |
| 根目录文档 | 2 | 0 | — | `汇总.md`（阶段验收技术汇总）、`README.md`（本说明） |
| **合计** | **126** | **83** | **19,324** | **覆盖前端编排、后端引擎、Python 记忆与校验、提示词、单测及完整复现证据** |

### 上游基准仓库版本（适配对象）

本提交仅包含在以下上游提交基础上**本人新增与修改**的源码，复现完整平台时按路径覆盖至对应仓库即可（详述见 [evidence/启动与依赖清单.md](evidence/启动与依赖清单.md)）：

| 上游仓库 | 验证所用的上游 Commit |
| --- | --- |
| `ymxiong/rsi-data-spring-boot` | `1243c62e72ab7a292480cffa4c4c65bc69d4cc7f`（Java `FLOW_RSI_N1_N6` 试点基于 `dev_examples` 分支 `f6d6dba`） |
| `ymxiong/rsi-data-platform` | `19320a16b6527c21dea0d7cd23bfcad75c955205` |
| `ymxiong/rsi-data-visual` | `b80f121c3752f5cb2b566983f0ba664c57c9d13c` |

---

## 2. 核心源代码文件目录导航

### 2.1 `services/rsi-memory-agent/`（56 个源码文件，15,281 行）

- **核心节点、记忆库与守卫模块（13 个）**
  - `n0_intent_guard.py` (1,022 行)：N0 意图契约、原文引文独立核验与输出/公式 AST 守卫
  - `n2_binding_probe.py` (279 行) & `n2_value_discovery.py` (109 行)：N2 只读 SQLite 字面值、连接重叠基数、日期与缺失值探针
  - `n3_query_memory_store.py` (702 行)：双库物理隔离（审计库 vs 白名单只读 FTS5 运行库）、不可变版本发布、退役/隔离机制
  - `n3_query_memory_runtime.py` (525 行)：N3 BM25 影子检索、`db_id` 门禁、N2 证据门控、`authoritative_facts` 单列
  - `n3_query_memory_ast.py` (1,039 行)：规则级 AST 核验器（年度客户粒度、赛事名、比率总体等）
  - `n3_memory.py` (156 行) & `n4_recovery_memory.py` (142 行)：旧 N3 通用提示与范围恢复规则加载器
  - `n4_binding_guard.py` (213 行)、`n4_recovery_checks.py` (175 行)、`memory_checks.py` (224 行)：N4 SQL 解析、绑定与范围规则硬检查
  - `sqlite_scoring.py` (137 行) & `sqlite_performance_rewrite.py` (293 行)：离线 BIRD exact-set EX 评分与 SQLite 超时查询诊断
- **平台编排驱动与本地服务（5 个）**
  - `bird_dev_flow.cjs` (72 行)：Node 侧加载平台随仓 `@horsecoder/flow` 驱动 115 题 N1–N6 配对回放
  - `n3_query_memory_flow.cjs` (100 行)：按平台 JSON 编排图驱动 BM25 10 题与 N0 实验回放
  - `demo_server.py` (403 行)：前端 `/memory-flow/editor` 单题实时演示边车服务
  - `rsi_dev_examples_bridge.py` (189 行)：Java `FLOW_RSI_N1_N6` 后端单阶段执行的 Python 桥接服务
  - `null_workflow_smoke.py` (220 行)：空工作流冒烟检查
- **自动化单元测试（7 个文件，共 65 个测试用例全部通过）**
  - `test_n0_experiment.py` (713 行)、`test_n3_query_memory.py` (684 行)、`test_n3_regressions.py` (158 行)、`test_n2_binding_probe.py` (126 行)、`test_n4_recovery_checks.py` (88 行)、`test_n2_value_discovery.py` (73 行)、`test_n4_binding_guard.py` (72 行)
- **受控实验回放与离线审计脚本（31 个）**
  - 含 115 题开关主对照（`bird_dev2024_n3_off_control.py`、`bird_dev2024_unrecovered_replay.py`、`bird_dev2024_compare_remaining.py`）、10 题 BM25 影子回放（`n3_query_memory_replay.py`）、N0 对照与全量续跑（`n0_experiment_replay.py`、`bird_dev2024_n0_full.py`）、N1/N2/N4 分段实验及 GPT-6 Luna 跨模型对照脚本（`bird_dev2024_*.py`、`bird_dev_*.py`）。

### 2.2 `rsi-data-platform/`（18 个源码/样式文件 + 7 个图/报告 JSON）

- `src/flows/flows_my.ts`：人工编排拓扑校验（`compileMemoryGraph`）与 `@horsecoder/flow` 注册/执行入口
- `src/flows/query_memory_lab_graph.json` & `src/flows/n0_experiment_graph.json`：6 节点 BM25 对照图与 7 节点 N0 对照图
- `app/memory-flow/`（`editor/page.tsx`, `flow-canvas.tsx`, `workspace.tsx`, `page.tsx`, `page.module.css`）：可视化连线编排与单题执行页
- `app/dev-examples-bird/page.tsx`：Java `FLOW_RSI_N1_N6` 推进、Python 执行、独立 EX 评分的双臂对照页面
- `app/query-memory-lab/`（含 `n0/`、`n0/full/`）：BM25 与 N0 冻结对照只读查看页
- `app/visual-editor/`、`app/page.tsx`、`next.config.ts`：可视化编排嵌入页、首页导航与本地代理路由

### 2.3 `rsi-data-spring-boot/` & `rsi-data-visual/` & `memory_registry/`

- `rsi-data-spring-boot/core-flow/src/main/resources/flow/Orchestration/flow-rsi-n1-n6.json`：Java 侧 `FLOW_RSI_N1_N6` 编排定义
- `rsi-data-spring-boot/.../core/flow/{BirdPilotController,BirdPilotRuns,FlowCodeRsiStages}.java`：Java `FlowEngine` 节点注册、并发运行管理与阶段推进
- `rsi-data-spring-boot/.../core/local/BirdSummaryController.java`：本地只读 BIRD SQLite 联调检查接口
- `rsi-data-visual/demo/{index.tsx,delete.svg}`：`@horsecoder/visual-core` 画布 iframe 通信桥接
- `memory_registry/`：`bird_sqlite_n4_recovery_v1.json`（115 题验收规则）、`n3_query_memory_rules_v1.json`（BM25 白名单规则）、`n3_query_memory_audit_refs_v1.json`（隔离审计引用）、`bird_sqlite_n3_v1*.json`

---

## 3. 快速验证与复现

### 3.1 运行自动化单元测试（无需外部 API Key）

Python 依赖仅需标准库 + `sqlglot`（新环境 `pip install sqlglot`）。
- **53 项离线单元测试**（零外部 `.sqlite` 数据库依赖，克隆仓库后任意路径开箱即跑）：

```powershell
# PowerShell（在仓库根目录或本目录下，将 PYTHONPATH 指向 services/rsi-memory-agent）
$env:PYTHONPATH = "services/rsi-memory-agent"
python -m unittest test_n2_value_discovery test_n3_query_memory test_n4_binding_guard test_n4_recovery_checks test_n0_experiment.TestN0GuardAndConstraints test_n0_experiment.TestN0PipelineAndNodeFlow.test_stage_whitelist_on_handler_for -v
```

- **全部 65 项测试（含 12 项依赖本地 BIRD Dev `.sqlite` 快照的集成测试）**：在包含 `data/bird-dev/dev_databases/*.sqlite` 的本地工作区运行：

```powershell
python -m unittest discover -s services/rsi-memory-agent -p "test_*.py" -v
```

预期结果：离线 53/53 `OK`；完整工作区 65/65 `OK`（覆盖 N0 引文与输出硬校验、N2 探针与基数、N3 FTS5 双库隔离/白名单/BM25 稳定性/退役隔离、N4 绑定与范围规则 AST 守卫）。

### 3.2 核验 12 道回归题的冻结轨迹与 EX

无需重跑大模型，可直接核对 `evidence/` 下的冻结三向评分与完整节点轨迹：
- 评分总表：[evidence/bird_dev2024_three_way_115_ex.json](evidence/bird_dev2024_three_way_115_ex.json)
- 关 N3 轨迹：[evidence/bird_dev2024_n3_off_115.json](evidence/bird_dev2024_n3_off_115.json)
- 开 N3 轨迹：[evidence/bird_dev2024_scoped_memory_115_final.json](evidence/bird_dev2024_scoped_memory_115_final.json)
- Java + 浏览器实测轨迹与截图：[evidence/dev-examples-bird-browser-verification.json](evidence/dev-examples-bird-browser-verification.json)、[D24-0440.png](evidence/dev-examples-D24-0440.png)、[D24-1475.png](evidence/dev-examples-D24-1475.png)

### 3.3 完整前后端本地联调启动

依赖版本、Maven/Node 配置及前后端启动命令见 [evidence/启动与依赖清单.md](evidence/启动与依赖清单.md)。

---