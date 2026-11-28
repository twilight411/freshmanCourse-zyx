# BIRD case28 · D24-1036

**比较阈值限定在 2012 年总体**

把均值输入和外层候选都限定到 2012 年、可连接的球队属性行。分母保留该总体的行数。

## 原题与错误来源

> List the long name of teams with above-average build-up play passing in 2012.

审阅页轮次 full_sqlite_deepseek，原题编号 #1036，数据库 european_football_2。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。子查询计算 AVG(buildUpPlayPassing) 时漏掉了 strftime('%Y', date) = '2012' 的年份过滤条件，导致用全时段均值替代 2012 年均值，预测多返回 8 支球队（136 行 vs 参考 128 行，overlap=128）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 136 | 136 | 1 | 0 |
| 修订 SQL | 128 | 128 | 1 | 1 |
| 参考 SQL | 128 | 128 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 136 行，参考返回 128 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
