# 第 4 轮 · BIRD 人工结构编排与查询记忆阶段验收汇总（索引）

本阶段（2026-11-26）在 `rsi-data-platform` 及其配套 Java / Visual / Python 栈上完成人工六节点结构编排（`N1 → N6`）、查询记忆（N3）与证据/AST 守卫，并在 BIRD Dev 2024 上完成受控对照回放与全量消融审计。

为避免正本与副本漂移，完整验收报告、逐题前后 SQL 对照、负结果拆账、下一阶段受约束 DAG 设想及全部源码/复现证据均集中保存在对应实验目录：

- **完整阶段技术汇总（推荐优先阅读）**：[experiments/round4_rsi_orchestration/汇总.md](../experiments/round4_rsi_orchestration/汇总.md)
- **源代码统计、目录导航与单测复现说明**：[experiments/round4_rsi_orchestration/README.md](../experiments/round4_rsi_orchestration/README.md)
- **115 题受控开关配对评分与轨迹**：[bird_dev2024_three_way_115_ex.json](../experiments/round4_rsi_orchestration/evidence/bird_dev2024_three_way_115_ex.json) · [关 N3 轨迹](../experiments/round4_rsi_orchestration/evidence/bird_dev2024_n3_off_115.json) · [开 N3 轨迹](../experiments/round4_rsi_orchestration/evidence/bird_dev2024_scoped_memory_115_final.json)
- **Java `FLOW_RSI_N1_N6` + 浏览器双臂实测证据**：[dev-examples-bird-browser-verification.json](../experiments/round4_rsi_orchestration/evidence/dev-examples-bird-browser-verification.json)

## 核心指标速览

| 实验批次 | 样本量 | 对照设置 | EX 结果 | 备注 |
| --- | ---: | --- | --- | --- |
| 旧 N3 开关受控配对（主验收） | 115 题 | 关 N3 vs 开旧 N3（同模型、同冻结 `N1/N2`） | **8/115 → 23/115** | 17 题 `0→1`（失败恢复率 15.89%）、2 题 `1→0` 回归；完整呈现 12 道核验案例 |
| 旧工作流全量 N3 开关 | 1,534 题 | DeepSeek Flash 关旧 N3 vs 开旧 N3 | **1016/1534 → 1032/1534** | 相对直接生成基线 966/1534 净增 66 题 |
| BM25 影子实验（负结果） | 10 题 | 旧 N3 vs BM25 影子 N3 | **6/10 → 5/10** | 6 题召回、2 题注入、0 新增 EX（1 题相关 `EXISTS` 超时） |
| N0 + BM25 全量回放（负结果） | 1,534 题 | 旧工作流 vs 新版 N0 + BM25 | **1032/1534 → 983/1534** | 确认 13 题为 N0 输出硬锁误拦（修订后 15/15 离线释放全过，反事实 998/1534） |
