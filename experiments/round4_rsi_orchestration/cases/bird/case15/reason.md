# BIRD case15 · D24-0255

**第 255 题** · **toxicology · 分子毒理与化学结构** · **moderate** · **incorrect** · **主因 Schema Linking**

[查看 toxicology E-R 图](../../erd/bird-toxicology.svg)

**What proportion of single bonds are carcinogenic? Please provide your answer as a percentage with five decimal places.**

**中文题干**　单键中具有致癌性的比例是多少？请以保留五位小数的百分比形式提供答案。

**题目究竟想问啥**　计算单键（bond_type = '-'）中属于致癌分子（label = '+'）的比例，以保留五位小数的百分比形式返回。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`、`Analytical & Structural`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `carcinogenic_single_bond_percentage`（1 行 / 去重 1 行 / 含 NULL=否 / 16 ms），参考列 `ROUND(CAST(COUNT(CASE WHEN T2.label = '+' THEN T1.bond_id ELSE NULL END) AS REAL) * 100 / COUNT(T1.bond_id),5)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 使用 `LEFT JOIN molecule` 而非参考的 `INNER JOIN`，使分母 `COUNT(b.bond_id)` 纳入了在 `molecule` 表中无匹配记录的单键，导致比例由 39.75203 降至 29.23632。同时还使用 `printf('%.5f', ...)` 返回字符串而非数值。

**事后复核结论**　固定重跑修订改用 `INNER JOIN` 仅保留能关联到分子的单键，并以数值 `ROUND` 计算五位小数，同时修正了分母范围与返回类型（三者均返回 1 行）。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- JOIN 类型不同（INNER JOIN vs LEFT JOIN）
- 聚合函数不同（预测 ['COUNT', 'SUM'] vs 参考 ['COUNT']）

### AST 子句级差异清单

- `JOIN 类型：预测 ['LEFT'] vs 参考 ['INNER']`
- `聚合函数：预测 ['COUNT', 'SUM'] vs 参考 ['COUNT']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT printf(
  '%.5f',
  SUM(CASE WHEN m.label = '+' THEN 1 ELSE 0 END) * 100.0 / COUNT(b.bond_id)
) AS carcinogenic_single_bond_percentage
FROM bond b
LEFT JOIN molecule m ON b.molecule_id = m.molecule_id
WHERE b.bond_type = '-';
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "29.23632"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT ROUND(CAST(COUNT(CASE WHEN T2.label = '+' THEN T1.bond_id ELSE NULL END) AS REAL) * 100 / COUNT(T1.bond_id),5) FROM bond AS T1 INNER JOIN molecule AS T2 ON T1.molecule_id = T2.molecule_id WHERE T1.bond_type = '-'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    39.75203
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    "29.23632"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    39.75203
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　以 INNER JOIN 保留能关联到分子的单键，并使用数值 ROUND 计算五位小数。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT ROUND(100.0*SUM(m.label='+')/COUNT(b.bond_id),5) AS percentage FROM bond b JOIN molecule m USING (molecule_id) WHERE b.bond_type='-'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    39.75203
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
