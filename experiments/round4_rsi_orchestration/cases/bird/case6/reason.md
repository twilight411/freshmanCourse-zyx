# BIRD case6 · D24-0089

**使用实库存储的地区大小写**

把 East Bohemia 改为库内的 east Bohemia。保留账户频率条件和地区连接。

## 原题与错误来源

> How many accounts who choose issuance after transaction are staying in East Bohemia region?

审阅页轮次 full_sqlite_deepseek，原题编号 #89，数据库 financial。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。WHERE 条件中将 `district.A3` 写成 `'East Bohemia'`，而实库存储值为首字母小写的 `'east Bohemia'`，SQLite 区分大小写导致过滤命中为空（预测 0 vs 参考 13）。

修订来源为审阅页保留的人工 SQL。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
