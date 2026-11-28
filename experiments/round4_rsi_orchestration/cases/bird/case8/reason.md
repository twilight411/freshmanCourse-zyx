# BIRD case8 · D24-0137

**运行中合同包含两种状态**

按 Evidence 同时纳入 C 和 D，保留地区 1 的账户约束。

## 原题与错误来源

> How many accounts have running contracts in Branch location 1?

审阅页轮次 full_sqlite_deepseek，原题编号 #137，数据库 financial。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。WHERE 条件只筛选了 l.status = 'C'，遗漏了 Evidence 中同样定义为运行中合同的 status = 'D'，导致统计结果少计 4 个账户（预测 43 vs 参考 47）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
