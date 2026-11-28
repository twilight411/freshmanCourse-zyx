# BIRD case32 · D24-1196

**按有效症状值计算频次**

空值不应成为最常见症状。先排除空症状，按非空 Symptoms 的频次降序排序。

## 原题与错误来源

> What is the most common sign of patients with SLE disease?

审阅页轮次 full_sqlite_deepseek，原题编号 #1196，数据库 thrombosis_prediction。错题的题意歧义列表为空。

审阅页归类为 Analytical & Structural。排序时使用 `COUNT(*)` 而非 `COUNT(Symptoms)` 且未过滤 `Symptoms IS NOT NULL`，导致空值分组计为最大频次并返回 `[[None]]`，而 Gold 用 `COUNT(Symptoms)` 自动忽略 NULL 返回 `[['CNS lupus']]`。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
