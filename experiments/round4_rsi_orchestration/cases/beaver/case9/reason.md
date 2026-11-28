# BEAVER case9 · nova_395

**状态总计要跨状态把用户再次去重**

metadata 是实例资格，COUNT DISTINCT UUID 保留实例粒度。GRAND TOTAL 对原始合格集合重算 distinct user，不能把各状态的 distinct count 相加。 初答 ROLLUP 计算总计但给状态列 NULL。修订用 GROUPING 识别总计，将其标成 TOTAL，并显式以 UUID 去重。

题目原文

> For each VM state, list the VM state, the total number of instances that are on host 'blaze8-12' and have at least one instance system metadata entry where the metadata key is 'image_image_type', and the number of distinct users for those instances. Do not repeat the VM state if it is the same as the previous row. Include a grand total row. Do not return any rounded answers.

数据源为 `nova`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 4 | 4 | 3 | 0 |
| 调整后 SQL | 4 | 4 | 3 | 1 |
| 数据集参考 SQL | 4 | 4 | 3 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
