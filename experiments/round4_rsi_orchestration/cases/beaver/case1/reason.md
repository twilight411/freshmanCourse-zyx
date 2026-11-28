# BEAVER case1 · dw_real_2

**分组键可以参与计算而不进入输出**

每个 instructor key × subject-offered key 算材料数，最后只输出教师名、题名和计数，然后去重。明细表的 822 条可连接记录中有 639 条非空 ISBN。 原查询用了正确的两把分组键，但 COUNT(*) 把题面未定义的‘材料量’解释为分配记录数。对齐标注时连目录表，用 COUNT(catalog_isbn)，再在三列投影上 DISTINCT。

题目原文

> List the unique course instructor names, course titles, and the amount of material for each course instructor key and the key of subject offered.

数据源为 `dw`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 788 | 788 | 3 | 0 |
| 调整后 SQL | 201 | 201 | 3 | 1 |
| 数据集参考 SQL | 201 | 201 | 3 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 返回 788 行，参考返回 201 行。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
