# BEAVER case3 · dw_real_116

**楼高、可见楼层数和楼层跨度会选出不同楼**

显式比较三种量。库内楼层跨度最大为 MACGREGOR HOUSE（18），房间表不同楼层数最大为 BUILDING E37（30），楼高最大为 MORRIS & SOPHIE CHANG BUILDING（97.4）。 我的‘最多楼层’被映射为 COUNT(DISTINCT room.floor)。修订按参考的 MAX(LEVEL_ID)−MIN(LEVEL_ID) 计算，再用 DENSE_RANK 保留并列。

题目原文

> List the names of the buildings with the most floors. If there are ties, list each one separately.

数据源为 `dw`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
