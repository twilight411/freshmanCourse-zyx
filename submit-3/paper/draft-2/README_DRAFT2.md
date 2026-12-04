# Draft 1.5 → Draft 2 架构升级与写作优化总览

[draft-2](file:///D:/Text2SQL/paper/draft-2) 保留了 [draft-1.5](file:///D:/Text2SQL/paper/draft-1.5) 的全部形式化深度与 100% 磁盘核实数据，同时吸收了 MAC-SQL（COLING 2025）在**单向数据流叙事、图文配比与阅读轻盈度**上的长处，完成四项结构性升级：

1. **Section 3 彻底重构为单向数据流（与引言三大决策 1-to-1 对齐）**：
   - `3.1 Problem Formulation & Overview` + **新增 Figure 2（端到端架构与 3 组 BIRD 真实 SQL 案例大图）**；
   - `3.2 Content-Grounded Planning & Deterministic Compilation`（将原 3.4.1 编译与完备性门控顺流前移，对应**决策 ①**）；
   - `3.3 Gated Cross-Database Reuse & Static AST Diagnostics`（将原 3.2.3 的静态 AST 诊断与原 3.4.2 的两轮重试合入回退路径，与检索门控构成同一粒度契约的一体两面，彻底消除时间线横跳，对应**决策 ②**）；
   - `3.4 Dual De-Anchored Post-Verification`（聚焦执行反馈修复 + 血缘感知 AST 投影裁剪 + 按阶段分块注释的 Algorithm 1，对应**决策 ③**）。
2. **方法论主次边界纯粹化**：将面向轻量基座 `deepseek-flash` 的两项扩展（Unresolved-Binding De-Anchoring `11→5` 与 Evidence-Formula Audit `1→0`）从 Section 3 抽离，清晰归位至 Section 4.4 作为跨模型诊断性扩展。
3. **Section 1 末段数字减法**：将 [01_introduction.tex](file:///D:/Text2SQL/paper/draft-2/01_introduction.tex) 结尾段精简 ~30%，聚焦 4 个最强锚点（`gpt-6-luna` 66.12% / 显著胜 MAC-SQL +2.15 pp / 省 34.0% Prompt Token；Unseen 66.41%；BIRD 2025.11 69.82%/70.33%；`deepseek-flash` 69.04% 第一），避免引言末尾信息过载。
4. **Section 4 新增双模型 Pareto 矢量图 Figure 3**：使用全部从磁盘实测的精确坐标绘制 `gpt-6-luna` 与 `deepseek-flash` 双面板 Prompt Tokens vs. EX 散点图，极大缓解纯表格疲劳，并标注 8 页会议投稿时的正文/附录拆分位点（Tables 7–8 可选入附录）。
