# BIRD case6 · D24-1013

**用赛事范围约束圈速计算**

对 SQL 候选保留目标赛事和年份的约束。旧轨迹里 N4 首次候选被范围规则拦截，第二次候选在正确赛事的圈速集合上计算。

题目原文

> What is the lap record for the Austrian Grand Prix Circuit?

数据源为 `formula_1`。BIRD Dev 2024 + 第 4 轮 N3 关/开历史轨迹的 N4 候选，复用相同题号既有人工规则。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。 本次原 SQL 样本 `[[None]]`，修订后样本 `[['1:07.411']]`。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
