# BIRD case7 · D24-0093

**地区筛选值用库内大小写**

使用 north Bohemia，保留男性和平均工资门槛。

## 原题与错误来源

> How many male customers who are living in North Bohemia have average salary greater than 8000?

审阅页轮次 full_sqlite_deepseek，原题编号 #93，数据库 financial。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。WHERE 条件中将 `district.A3` 写为 `'North Bohemia'`，与实库存储值 `'north Bohemia'` 大小写不匹配，SQLite 区分大小写导致返回计数为 0（预测 0 vs 参考 280）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
