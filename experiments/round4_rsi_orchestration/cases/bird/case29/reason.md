# BIRD case29 · D24-1142

**使用完整的意大利联赛名**

查询联赛表中的完整枚举 Italy Serie A，保留 2015/2016 赛季条件。

## 原题与错误来源

> In the 2015–2016 season, how many games were played in the Italian Serie A league?

审阅页轮次 full_sqlite_deepseek，原题编号 #1142，数据库 european_football_2。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。实库中 League.name 存储为包含国家前缀的 'Italy Serie A'，但模型将国家与联赛名拆分并过滤 l.name = 'Serie A'，导致 WHERE 条件匹配 0 行，COUNT(*) 返回 0（参考值为 380）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
