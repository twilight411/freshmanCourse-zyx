# BIRD case16 · D24-0357

**排除缺失的促销类型**

先限定卡名 Duress，再排除没有促销类型的印刷版本。

## 原题与错误来源

> What type of promotion is of card 'Duress'?

审阅页轮次 full_sqlite_deepseek，原题编号 #357，数据库 card_games。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。遗漏 `promoTypes IS NOT NULL` 过滤条件，导致把非促销印刷版本也查出，返回 29 行且包含大量 `NULL`（Gold 仅返回 4 行非空值）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 29 | 4 | 1 | 0 |
| 修订 SQL | 4 | 3 | 1 | 1 |
| 参考 SQL | 4 | 3 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 29 行，参考返回 4 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
