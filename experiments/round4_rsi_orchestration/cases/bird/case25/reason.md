# BIRD case25 · D24-0866

**恢复车手姓名的两个输出列**

保留赛事和圈速筛选，同时投影名、姓和 URL 三列。

## 原题与错误来源

> Who was the player that got the lap time of 0:01:27 in the race No. 161? Show his introduction website.

审阅页轮次 full_sqlite_deepseek，原题编号 #866，数据库 formula_1。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。模型漏选了题干“Who was the player”要求的车手姓名列 drivers.forename 和 drivers.surname，仅返回了 drivers.url 一列（预测 9 行 1 列，col_subset=True，参考为 9 行 3 列）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 9 | 9 | 1 | 0 |
| 修订 SQL | 9 | 9 | 3 | 1 |
| 参考 SQL | 9 | 9 | 3 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的输出列数与参考不同。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
