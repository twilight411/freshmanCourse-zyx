# BIRD case12 · D24-0223

**将键的两端归到一个输出列**

connected 双向保存每个键。按 bond_id 限定后取 atom_id 一列，两个方向分别给出两个原子。

## 原题与错误来源

> What are the atom IDs of the bond TR000_2_5?

审阅页轮次 full_sqlite_deepseek，原题编号 #223，数据库 toxicology。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。同时选取了 atom_id 和 atom_id2 两列，因 connected 双向存储输出 [['TR000_2', 'TR000_5'], ['TR000_5', 'TR000_2']]，比 Gold SQL 的单列 [['TR000_2'], ['TR000_5']] 多返回一列。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 2 | 2 | 2 | 0 |
| 修订 SQL | 2 | 2 | 1 | 1 |
| 参考 SQL | 2 | 2 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的输出列数与参考不同。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
