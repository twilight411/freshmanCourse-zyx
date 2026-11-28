# BIRD case36 · D24-1464

**统一日期格式并保留已出席成员**

将日期写成 ISO 格式。根据出席记录限定成员并按最终三列去重。

## 原题与错误来源

> Write the full names of students who received funds on the date of 9/9/2019 and include the amount received.

审阅页轮次 full_sqlite_deepseek，原题编号 #1464，数据库 student_club。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。WHERE 条件中直接沿用题干的日期字面量 '9/9/2019'，而库中 income.date_received 存储为 ISO 格式 '2019-09-09'，导致过滤匹配失败返回 0 行（Gold 为 2 行）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 0 | 0 | 3 | 0 |
| 修订 SQL | 2 | 2 | 3 | 1 |
| 参考 SQL | 2 | 2 | 3 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 0 行，参考返回 2 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
