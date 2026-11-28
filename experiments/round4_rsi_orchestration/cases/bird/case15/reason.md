# BIRD case15 · D24-0255

**有效分子内的单键比例**

以 INNER JOIN 保留能关联到分子的单键，并使用数值 ROUND 计算五位小数。

## 原题与错误来源

> What proportion of single bonds are carcinogenic? Please provide your answer as a percentage with five decimal places.

审阅页轮次 full_sqlite_deepseek，原题编号 #255，数据库 toxicology。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。模型使用 LEFT JOIN molecule 而非 Gold 的 INNER JOIN molecule，导致分母 COUNT(b.bond_id) 纳入了在 molecule 表中无匹配记录的单键，比例由 39.75203 降至 29.23632；同时使用 printf('%.5f', ...) 返回字符串而非数值。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
