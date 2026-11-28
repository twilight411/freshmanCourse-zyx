# BIRD case3 · D24-0070

**使用学校组织类别代码**

用 SOC=69 表示 District Community Day Schools，保留县和开闭状态条件。

## 原题与错误来源

> How many active and closed District Community Day Schools are there in the county of Alpine?

审阅页轮次 full_sqlite_deepseek，原题编号 #70，数据库 california_schools。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。将 'District Community Day Schools' 错映射到 schools.EdOpsName 列（而非 SOC = 69 / SOCType），导致过滤无匹配，预测返回 0（参考 2）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
