# BIRD case4 · D24-0075

**从学校表取学段和校名**

资助项目和县代码仍由 frpm 筛选。通过 CDSCode 绑定 schools，按题意投影学段和校名。

## 原题与错误来源

> What is the educational level name for the schools with Breakfast Provision 2 in county code 37? Indicate the name of the school.

审阅页轮次 full_sqlite_deepseek，原题编号 #75，数据库 california_schools。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。未关联 schools 表获取 EILName，而是错用 frpm.`School Type`（返回 'Elementary Schools (Public)' 而非 'Elementary'）且将两列输出顺序颠倒，导致 8 行全部不匹配（overlap=0）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 8 | 8 | 2 | 0 |
| 修订 SQL | 8 | 8 | 2 | 1 |
| 参考 SQL | 8 | 8 | 2 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
