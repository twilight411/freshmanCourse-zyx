# BIRD case7 · D24-1015

**赛事范围同时约束速度与车手**

在指定赛事及年份的圈速记录里计算极值，再关联该记录的车手。旧轨迹记录 N4 首次硬拦和第二次通过，避免从无关站点取极值。

题目原文

> In which Formula_1 race was the lap record for the Austrian Grand Prix Circuit set?

数据源为 `formula_1`。BIRD Dev 2024 + 第 4 轮 N3 关/开历史轨迹的 N4 候选，复用相同题号既有人工规则。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 0 | 0 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 返回 0 行，参考返回 1 行。 本次原 SQL 样本 `[]`，修订后样本 `[['Austrian Grand Prix']]`。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
