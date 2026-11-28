# BIRD case21 · D24-0431

**修正海外发行条件与套牌语言来源**

使用 isForeignOnly=0，用套牌翻译限定日语，返回套牌名和编号。

## 原题与错误来源

> Which set is not available outside of the United States and has foil cards with Japanese writing on them? Please include the set ID in your response.

审阅页轮次 full_sqlite_deepseek，原题编号 #431，数据库 card_games。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。预测 SQL 将“not available outside of the United States”误写为 `s.isForeignOnly = 1`（应为 `0`），同时关联了 `cards` 与 `foreign_data` 且漏选 `s.name`，导致返回 0 行（Gold 返回 10 行 2 列）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 0 | 0 | 1 | 0 |
| 修订 SQL | 10 | 10 | 2 | 1 |
| 参考 SQL | 10 | 10 | 2 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的输出列数与参考不同。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
