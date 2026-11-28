# BIRD case31 · D24-1178

**排除缺失的首次就诊日期**

要求最早实际日期，先过滤 First Date 为空的 AORTITIS 记录，再升序选第一条。

## 原题与错误来源

> What was the gender of the first AORTITIS diagnosed patient?

审阅页轮次 full_sqlite_deepseek，原题编号 #1178，数据库 thrombosis_prediction。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。模型未过滤 `` `First Date` IS NOT NULL ``，在 SQLite 中 `ORDER BY ASC` 会将 `NULL` 排在最前，导致误取 `First Date` 为 NULL 的男性患者 `[['M']]`（Gold 为 `[['F']]`）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
