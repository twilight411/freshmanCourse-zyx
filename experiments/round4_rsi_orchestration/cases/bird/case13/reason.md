# BIRD case13 · D24-0227

**按数值类型保留三位小数**

把将结果转为文本的 printf 改成 ROUND，保留阳性分子百分比。

## 原题与错误来源

> What is the percentage of molecules that are carcinogenic? Please provide your answer as a percentage with three decimal places.

审阅页轮次 full_sqlite_deepseek，原题编号 #227，数据库 toxicology。错题的题意歧义列表为空。

审阅页归类为 Analytical & Structural。使用 printf('%.3f', ...) 返回字符串 '44.315'，而 Gold 使用 ROUND(..., 3) 返回浮点数 44.315，导致类型不匹配（TEXT vs REAL）且执行比对失败。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
