# BIRD case12 · D24-0223

**第 223 题** · **toxicology · 分子毒理与化学结构** · **simple** · **incorrect** · **主因 Schema Linking**

[查看 toxicology E-R 图](../../erd/bird-toxicology.svg)

**What are the atom IDs of the bond TR000_2_5?**

**中文题干**　键 TR000_2_5 的原子 ID 是什么？

**题目究竟想问啥**　查询键 ID 为 'TR000_2_5' 所连接的原子 ID 列表。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　输出列数不同（预测 2 列，参考 1 列）（仅预测 2 行，仅参考 2 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `atom_id`、`atom_id2`（2 行 / 去重 2 行 / 含 NULL=否 / 31 ms），参考列 `atom_id`（2 行 / 去重 2 行 / 含 NULL=否 / 0 ms）。

connected 表对每个化学键已双向存储记录，但原 SQL 在 SELECT 中同时选取了 atom_id 和 atom_id2 两列。查询返回两列两行（[['TR000_2', 'TR000_5'], ['TR000_5', 'TR000_2']]），比参考 SQL 的单列输出（[['TR000_2'], ['TR000_5']]）多出一列。

**事后复核结论**　固定重跑在按 bond_id 筛选后仅选取 atom_id 一列，依托 connected 表双向存储特性即可在两行中分别返回两个原子 ID，与参考单列输出对齐。

### 实库数据验证证据

- 修订查询返回 2 行 / 去重 2 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- SELECT 输出列数不同（预测 2 列 vs 参考 1 列）
- 输出列范围歧义：核心答案值已包含，但返回列数与参考 SQL 不一致

### AST 子句级差异清单

- `SELECT 列数：预测 2 vs 参考 1`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT atom_id, atom_id2
FROM connected
WHERE bond_id = 'TR000_2_5';
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "TR000_2",
    "TR000_5"
  ],
  [
    "TR000_5",
    "TR000_2"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT T.atom_id FROM connected AS T WHERE T.bond_id = 'TR000_2_5'
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "TR000_2"
  ],
  [
    "TR000_5"
  ]
]
```

**差异行集合对比（仅预测有 2 行，仅参考有 2 行）**

仅原查询出现的行（样例）

```json
[
  [
    "TR000_2",
    "TR000_5"
  ],
  [
    "TR000_5",
    "TR000_2"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "TR000_2"
  ],
  [
    "TR000_5"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　connected 双向保存每个键。按 bond_id 限定后取 atom_id 一列，两个方向分别给出两个原子。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT c.atom_id AS atom FROM connected c WHERE c.bond_id='TR000_2_5'
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "TR000_2"
  ],
  [
    "TR000_5"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
