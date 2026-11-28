# BIRD case17 · D24-0359

**排除缺失的原始卡牌类型**

该卡的多个版本可能缺少 originalType。保留具有实际原始类型的记录。

## 原题与错误来源

> What is the type of the card "Ancestor's Chosen" as originally printed?

审阅页轮次 full_sqlite_deepseek，原题编号 #359，数据库 card_games。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。遗漏 `originalType IS NOT NULL` 过滤条件，导致比 Gold（3 行）多返回了 1 行 `NULL`（共 4 行）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 4 | 4 | 1 | 0 |
| 修订 SQL | 3 | 3 | 1 | 1 |
| 参考 SQL | 3 | 3 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 4 行，参考返回 3 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
