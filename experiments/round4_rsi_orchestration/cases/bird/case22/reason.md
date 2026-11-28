# BIRD case22 · D24-0500

**去掉空日文译名**

保留 Fellwar Stone 的套牌翻译连接与日语条件，同时排除 translation 为空。

## 原题与错误来源

> Tell the Japanese name of the set which card "Fellwar Stone" is in it.

审阅页轮次 full_sqlite_deepseek，原题编号 #500，数据库 card_games。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。缺少 `st.translation IS NOT NULL` 过滤条件，虽用 `DISTINCT` 命中全部 5 个有效译名，但多返回了 1 行 `NULL`（预测 6 行 vs 参考 5 行）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 6 | 6 | 1 | 0 |
| 修订 SQL | 5 | 5 | 1 | 1 |
| 参考 SQL | 5 | 5 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 6 行，参考返回 5 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
