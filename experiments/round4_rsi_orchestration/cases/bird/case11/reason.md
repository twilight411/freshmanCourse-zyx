# BIRD case11 · D24-0192

**扩充贷款平均值的运行状态集合**

把 D 状态补到贷款筛选中。保持账户频率不变，再求符合条件贷款金额均值。

## 原题与错误来源

> What is the average amount of loan which are still on running contract with statement issuance after each transaction?

审阅页轮次 full_sqlite_deepseek，原题编号 #192，数据库 financial。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。`WHERE` 条件仅筛选了 `loan.status = 'C'`，遗漏了 Evidence 中明确同属 running contract 的 `status = 'D'`，导致平均贷款金额偏差（预测 195839.33 vs 参考 192836.57）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
