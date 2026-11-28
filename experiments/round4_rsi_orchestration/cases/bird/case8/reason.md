# BIRD case8 · D24-1016

**定位单场赛事中的最快圈速**

先使用赛事名和年份绑定目标 raceId，再区分圈速最小值与对应车手。赛事条件进入极值计算的输入集合。

题目原文

> In the race a driver set the lap record for the Austrian Grand Prix Circuit, how long did he spent at the pit stop at that same race?

数据源为 `formula_1`。BIRD Dev 2024 + 第 4 轮 N3 关/开历史轨迹的 N4 候选，复用相同题号既有人工规则。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 0 | 0 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 返回 0 行，参考返回 1 行。 本次原 SQL 样本 `[]`，修订后样本 `[['20.761']]`。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
