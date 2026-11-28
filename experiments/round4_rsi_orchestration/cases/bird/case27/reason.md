# BIRD case27 · D24-1022

**排除最小潜力排序中的空值**

先剔除潜力未知的记录，再排序取球员偏好脚。

## 原题与错误来源

> What is the preferred foot when attacking of the player with the lowest potential?

审阅页轮次 full_sqlite_deepseek，原题编号 #1022，数据库 european_football_2。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。未添加 WHERE potential IS NOT NULL 过滤空值；SQLite 中 ASC 排序将 NULL 排在最前，导致预测返回 [[None]]（has_null=True），而参考结果为 [['right']]。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
