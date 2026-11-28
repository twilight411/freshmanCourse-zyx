# BEAVER case7 · neutron_480

**有路由是资格，连接路由会重复计地址池**

目标子网有 1 个不同地址池、2 条不同路由目的地。子网同时连接两侧后，实际扩大到 2 行。 初答的 EXISTS 保留有路由的子网，同时返回实际地址池数 1。附上的第二份 SQL 故意复现 JOIN 膨胀，用来验证参考为何得到 2。业务解仍选择初答。

题目原文

> For subnets that have DHCP enabled and whose subnet ID is in ('012993ae-5d73-4aad-834b-e87a31e99d48'), what is the minimum subnet IP version and the total number of IP allocation pools associated with those subnets, considering only subnets that also have at least one subnet route? Do not return any rounded answers.

数据源为 `neutron`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 2 | 0 |
| 调整后 SQL | 1 | 1 | 2 | 1 |
| 数据集参考 SQL | 1 | 1 | 2 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
