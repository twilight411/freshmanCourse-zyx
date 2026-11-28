# BIRD case5 · D24-0077

**学校年级范围与资格比例分开绑定**

用 schools.GSserved 判断 K-9，按 frpm 的人数和入学数计算百分比。

## 原题与错误来源

> Which schools served a grade span of Kindergarten to 9th grade in the county of Los Angeles and what is its Percent (%) Eligible FRPM (Ages 5-17)?

审阅页轮次 full_sqlite_deepseek，原题编号 #77，数据库 california_schools。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。未关联 schools 表，改用 frpm.`Low Grade` = 'K' AND `High Grade` = '9' 替代 schools.GSserved = 'K-9'，导致返回 0 行（参考 2 行）；同时直接取了库中 0~1 小数列 `Percent (%) Eligible FRPM (Ages 5-17)` 而未按 Evidence 公式乘 100。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 0 | 0 | 2 | 0 |
| 修订 SQL | 2 | 2 | 2 | 1 |
| 参考 SQL | 2 | 2 | 2 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 0 行，参考返回 2 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
