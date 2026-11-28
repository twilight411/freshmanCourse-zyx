# BIRD case20 · D24-0430

**用套牌翻译并返回套牌名与编号**

语言绑定在 set_translations，按套牌编号排序，输出名称与编号。

## 原题与错误来源

> Please list top two sets of cards with their IDs that have Italian-language cards and are located in the Shadowmoor block in alphabetical order.

审阅页轮次 full_sqlite_deepseek，原题编号 #430，数据库 card_games。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。预测 SQL 仅输出了 `s.id` 1 列（返回 2 行 `[[101], [485]]`，`col_subset=True`），遗漏了题干要求的套牌名称 `sets.name`（Gold 返回 `['name', 'id']` 2 列）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 2 | 2 | 1 | 0 |
| 修订 SQL | 2 | 2 | 2 | 1 |
| 参考 SQL | 2 | 2 | 2 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的输出列数与参考不同。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
