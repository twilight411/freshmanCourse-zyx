# BIRD case14 · D24-0245

**第 245 题** · **toxicology · 分子毒理与化学结构** · **moderate** · **incorrect** · **主因 Analytical & Structural**

[查看 toxicology E-R 图](../../erd/bird-toxicology.svg)

**What is the average number of bonds the atoms with the element iodine have?**

**中文题干**　含有碘元素的原子的平均键数是多少？

**题目究竟想问啥**　计算所有碘元素（element = 'i'）原子的平均成键数量。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`、`Schema Linking`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `CAST(COUNT(c.bond_id) AS REAL) / (SELECT COUNT(*) FROM atom WHERE element = 'i')`（1 行 / 去重 1 行 / 含 NULL=否 / 31 ms），参考列 `CAST(COUNT(T2.bond_id) AS REAL) / COUNT(T1.atom_id)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 关联 `connected` 表时使用了双向条件 `a.atom_id = c.atom_id OR a.atom_id = c.atom_id2`，但分子 `COUNT(c.bond_id)` 未对 `bond_id` 去重，导致每条键被重复计入两次，预测均值膨胀为 2.0（参考为 1.0）。

**事后复核结论**　固定重跑修订在限定元素 `'i'` 后改为按 `connected.atom_id` 单向连接，并在同一连接结果中分别计数，消除了键的重复统计（基线、修订与参考均返回 1 行）。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- JOIN 连接键或连接路径与参考不一致
- JOIN 类型不同（INNER JOIN vs LEFT JOIN）
- SELECT 输出字段不同（模型多 ['element'] / 漏 ['atom_id']）
- 聚合目标列不同（预测 ['bond_id'] vs 参考 ['atom_id', 'bond_id']）
- WHERE 文本筛选值不同（模型 ['i', 'i'] vs 参考 ['i']）

### AST 子句级差异清单

- `JOIN ON：预测 [(('atom', 'atom_id'), ('connected', 'atom_id')), (('atom', 'atom_id'), ('connected', 'atom_id2'))] vs 参考 [(('atom', 'atom_id'), ('connected', 'atom_id'))]`
- `JOIN 类型：预测 ['LEFT'] vs 参考 ['INNER']`
- `SELECT 列：模型独有 ['element']；参考独有 ['atom_id']`
- `WHERE 文本值：模型 ['i', 'i'] vs 参考 ['i']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT CAST(COUNT(c.bond_id) AS REAL) / (SELECT COUNT(*) FROM atom WHERE element = 'i')
FROM atom a
LEFT JOIN connected c ON a.atom_id = c.atom_id OR a.atom_id = c.atom_id2
WHERE a.element = 'i';
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    2.0
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT CAST(COUNT(T2.bond_id) AS REAL) / COUNT(T1.atom_id) FROM atom AS T1 INNER JOIN connected AS T2 ON T1.atom_id = T2.atom_id WHERE T1.element = 'i'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    1.0
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    2.0
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    1.0
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　限定元素 i，按 connected.atom_id 单向连接，在同一连接结果里分别计数。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT 1.0*COUNT(c.bond_id)/COUNT(a.atom_id) AS bond_atom_ratio FROM connected c JOIN atom a USING (atom_id) WHERE a.element='i'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    1.0
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
