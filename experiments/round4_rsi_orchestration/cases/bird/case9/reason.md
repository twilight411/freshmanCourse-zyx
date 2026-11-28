# BIRD case9 · D24-1258

**区分 RF 和 RA 字段**

改绑到 Laboratory.RA，并使用数据中表示正常的 '-' 和 '+-'。相似缩写 RF 对应另一列，查询会选错化验口径。

题目原文

> How many patients with a normal Rhuematoid Factor has a positive measure of degree of coagulation?

数据源为 `thrombosis_prediction`。BIRD Dev 2024 + 第 4 轮 N3 关/开历史轨迹的 N4 候选，复用相同题号既有人工规则。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。 本次原 SQL 样本 `[[0]]`，修订后样本 `[[1]]`。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
