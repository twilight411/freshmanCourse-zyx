# BIRD case30 · D24-1143

**使用完整的荷兰联赛名**

使用 Netherlands Eredivisie 定位联赛，通过 league_id 找对应赛事的主队最大进球数。

## 原题与错误来源

> What was the highest score of the home team in the Netherlands Eredivisie league?

审阅页轮次 full_sqlite_deepseek，原题编号 #1143，数据库 european_football_2。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。实库中 League.name 取值为 'Netherlands Eredivisie'，模型拆分过滤 c.name = 'Netherlands' AND l.name = 'Eredivisie' 导致无匹配比赛记录，MAX(home_team_goal) 返回 NULL（参考值为 10）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
