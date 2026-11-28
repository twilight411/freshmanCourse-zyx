# BIRD case19 · D24-0393

**对两项同时非空条件取反**

非强力闪卡包括任意一个 ID 缺失的情形，使用 OR 而非固定要求其中一列非空。

## 原题与错误来源

> On how many cards designed by John Avon is its foil non-powerful?

审阅页轮次 full_sqlite_deepseek，原题编号 #393，数据库 card_games。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。Evidence 定义 powerful foils 为两列均非 NULL，取反（non-powerful）应为 cardKingdomId IS NULL OR cardKingdomFoilId IS NULL；模型误写为 cardKingdomFoilId IS NOT NULL AND cardKingdomId IS NULL，导致预测值大幅偏少（37 vs 参考 739）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
