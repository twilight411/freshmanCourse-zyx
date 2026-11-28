# BIRD case26 · D24-0887

**跨赛季用赛事名匹配**

2000 和 2017 的赛事可能更换赛道，以赛事名判断 2000 年是否出现过。

## 原题与错误来源

> Name the races in year 2017 that are not hosted in year 2000.

审阅页轮次 full_sqlite_deepseek，原题编号 #887，数据库 formula_1。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。模型在 NOT IN 子查询中误用赛道主键 races.circuitId 而非比赛名称 races.name 进行对比，导致 2000 年举办过但 2017 年更换了赛道的奥地利大奖赛和美国大奖赛被误判为未举办，多返回 2 行（预测 9 行 vs 参考 7 行）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 9 | 9 | 1 | 0 |
| 修订 SQL | 7 | 7 | 1 | 1 |
| 参考 SQL | 7 | 7 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 9 行，参考返回 7 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
