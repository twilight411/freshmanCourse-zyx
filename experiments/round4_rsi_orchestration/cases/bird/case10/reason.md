# BIRD case10 · D24-1475

**把月行重聚合为客户年度**

先按客户汇总指定年的 Consumption，再用 HAVING 判断是否低于 30000。逐月过滤会把年度总额超过阈值的客户计入。

题目原文

> How many customers in KAM had a consumption of less than 30,000 for the year 2012?

数据源为 `debit_card_specializing`。BIRD Dev 2024 + 第 4 轮 N3 关/开历史轨迹的 N4 候选，复用相同题号既有人工规则。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。 本次原 SQL 样本 `[[1746]]`，修订后样本 `[[1123]]`。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
