# BIRD case18 · D24-0392

**按卡牌名去重后再取前三**

裁定表同一卡可有多条记录。先消除重复卡名，再对裁定日期排序并截取前三个卡名。

## 原题与错误来源

> Pick 3 cards with rarity of uncommon, list down name these cards according to ascending order of it's ruling date.

审阅页轮次 full_sqlite_deepseek，原题编号 #392，数据库 card_games。错题的题意歧义列表为空。

审阅页归类为 Analytical & Structural。在 cards 与 rulings（1:N）连接后未对 T1.name 使用 DISTINCT 去重，导致 LIMIT 3 返回的 3 行全部是同一张卡牌 'Guerrilla Tactics'（去重数 1 vs 参考 3）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 3 | 1 | 1 | 0 |
| 修订 SQL | 3 | 3 | 1 | 1 |
| 参考 SQL | 3 | 3 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
