# BIRD case10 · D24-0190

**地区大小写与年份条件独立保留**

将地区改为 east Bohemia，仍按 birth_date 的 1920 年筛选。

## 原题与错误来源

> How many clients who were born in 1920 stay in east Bohemia?

审阅页轮次 full_sqlite_deepseek，原题编号 #190，数据库 financial。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。`WHERE` 条件中将地区字面量大小写写错（误写为 `d.A3 = 'East Bohemia'`，库内实际为 `'east Bohemia'`），导致匹配失败返回 0（参考为 6）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
