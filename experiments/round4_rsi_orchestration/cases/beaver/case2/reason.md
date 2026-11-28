# BEAVER case2 · dw_real_24

**同为 797 行时，会话数仍可因分组层级而不同**

返回六项明细和一个会话计数。先确定‘总会话数’是每个活动、每个学期的活动，还是返回的明细组合？ 我先在活动×学期层求计数，再把它广播到明细。参考按活动、类别、会话名、开始结束时间及主办者分组，并在这一层数不同会话键。修订到参考的分组层。

题目原文

> Retrieve information about the IAP subjects, including their titles, categories, session titles, session start time, session end time, sponsor names, and total number of sessions.

数据源为 `dw`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 797 | 797 | 7 | 0 |
| 调整后 SQL | 797 | 797 | 7 | 1 |
| 数据集参考 SQL | 797 | 797 | 7 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
