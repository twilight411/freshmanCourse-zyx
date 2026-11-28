# BEAVER case6 · neutron_258

**先编号还是先过滤，可用同一条记录识别**

HAProxy 身份来自 PROVIDERRESOURCEASSOCIATIONS.PROVIDER_NAME。用同一批符合厂商条件的 4 条输出，比较平均阈值筛选前后的 row number。 厂商关系对了，但先筛了 total_connections>a。首个保留的 bjuakvpbywrsmksufdmw 在原始队列是第 2 行，在筛后成了第 1 行。修订把 ROW_NUMBER 移到阈值之前。

题目原文

> For load balancers provided by “haproxy”, list only those whose total connections are greater than the average total connections across all “haproxy” load balancers, and return the load balancer name, VIP address, bytes in, total connections, and the same row number ordered by load balancer name using a window frame of 2 preceding and 1 following rows. Do not return any rounded answers.

数据源为 `neutron`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 4 | 4 | 5 | 0 |
| 调整后 SQL | 4 | 4 | 5 | 1 |
| 数据集参考 SQL | 4 | 4 | 5 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
