# BIRD case1 · D24-0001

**资助比例与学校类型的字段绑定**

用 Educational Option Type 筛选继续教育学校。沿用审阅页人工 SQL 的 SQLite 整型比例口径，并排除无效分母。

## 原题与错误来源

> Please list the lowest three eligible free rates for students aged 5-17 in continuation schools.

审阅页轮次 full_sqlite_deepseek，原题编号 #1，数据库 california_schools。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。将“继续教育学校”错误映射到 frpm.`School Type` 列（应为 `Educational Option Type`），导致 WHERE 条件无匹配行，预测返回 0 行（参考为 3 行）。

修订来源为审阅页保留的人工 SQL。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 0 | 0 | 1 | 0 |
| 修订 SQL | 3 | 3 | 1 | 1 |
| 参考 SQL | 3 | 3 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 0 行，参考返回 3 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
