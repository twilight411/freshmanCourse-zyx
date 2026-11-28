# BIRD case2 · D24-0022

**排除汇总层级的空学校名**

考生最多的对象必须是学校。在排序前剔除 sname 为空的非学校记录。

## 原题与错误来源

> Which school in Contra Costa has the highest number of test takers?

审阅页轮次 full_sqlite_deepseek，原题编号 #22，数据库 california_schools。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。未在 WHERE 中排除 `sname IS NULL`（或未限定 `rtype = 'S'`），导致 `satscores` 中县/学区级汇总行（`sname` 为 NULL 且考生总数最大）排在首位，最终返回 `[[None]]`（参考为 `'Dougherty Valley High'`）。

修订来源为审阅页保留的人工 SQL。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
