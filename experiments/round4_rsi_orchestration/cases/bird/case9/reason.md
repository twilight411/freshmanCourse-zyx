# BIRD case9 · D24-0173

**账户频率与订单用途分别取证**

频率来自 account。订单按账户与用途聚合金额，筛选账户 3 的总额 3539。

## 原题与错误来源

> How often does account number 3 request an account statement to be released? What was the aim of debiting 3539 in total?

审阅页轮次 full_sqlite_deepseek，原题编号 #173，数据库 financial。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。第一问错选 trans 表统计 k_symbol = 'SLUZBY' 的条数（返回 13）而非查询 account.frequency（参考为 'POPLATEK MESICNE'）；第二问也错查 trans 表且未限 account_id = 3 与聚合（碰巧匹配到 'POJISTNE'）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 2 | 0 |
| 修订 SQL | 1 | 1 | 2 | 1 |
| 参考 SQL | 1 | 1 | 2 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
