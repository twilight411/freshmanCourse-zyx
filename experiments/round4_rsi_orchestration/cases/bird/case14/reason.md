# BIRD case14 · D24-0245

**分子和分母使用同一连接粒度**

限定元素 i，按 connected.atom_id 单向连接，在同一连接结果里分别计数。

## 原题与错误来源

> What is the average number of bonds the atoms with the element iodine have?

审阅页轮次 full_sqlite_deepseek，原题编号 #245，数据库 toxicology。错题的题意歧义列表为空。

审阅页归类为 Analytical & Structural。关联 connected 表时使用了双向条件 a.atom_id = c.atom_id OR a.atom_id = c.atom_id2，但分子 COUNT(c.bond_id) 未对 bond_id 去重，导致每条键被重复计算两次，预测均值膨胀为 2.0（参考 1.0）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
