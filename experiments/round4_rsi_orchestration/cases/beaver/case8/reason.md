# BEAVER case8 · neutron_550

**同 MTU 的 peer 组会改变 running sum**

固定同一 tenant、活动网络和 admin_state_up 分区，只换窗口的 ROWS 与 RANGE。三个 8958 MTU 的同值行在 RANGE 中都给出 26874，ROWS 则给出 8958、17916、26874。 初答显式 ROWS，参考省略 frame，MySQL 默认 RANGE。修订显式 RANGE，保留分区、排序、表与过滤，验证单处差异。

题目原文

> For networks that are ACTIVE and belong to tenant ID '98333a1a28e746fa8c629c83a818ad57', list the network name, tenant ID, and the standard attributes resource type, along with the running sum of MTU values within each admin_state_up group ordered by MTU. Do not return any rounded answers.

数据源为 `neutron`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 6 | 6 | 4 | 0 |
| 调整后 SQL | 6 | 6 | 4 | 1 |
| 数据集参考 SQL | 6 | 6 | 4 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
