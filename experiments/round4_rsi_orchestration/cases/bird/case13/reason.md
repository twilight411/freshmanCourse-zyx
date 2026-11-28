# BIRD case13 · D24-0227

**第 227 题** · **toxicology · 分子毒理与化学结构** · **simple** · **incorrect** · **主因 Analytical & Structural**

[查看 toxicology E-R 图](../../erd/bird-toxicology.svg)

**What is the percentage of molecules that are carcinogenic? Please provide your answer as a percentage with three decimal places.**

**中文题干**　致癌分子的百分比是多少？请以保留三位小数的百分比形式提供答案。

**题目究竟想问啥**　计算 molecule 表中致癌分子（label = '+'）占全部分子的百分比，并保留三位小数。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `percentage`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms），参考列 `ROUND(CAST(COUNT(CASE WHEN T.label = '+' THEN T.molecule_id ELSE NULL END) AS REAL) * 100 / COUNT(T.molecule_id),3)`（1 行 / 去重 1 行 / 含 NULL=否 / 15 ms）。

原 SQL 使用 `printf('%.3f', ...)` 格式化结果，返回了文本 `'44.315'` 而非浮点数 `44.315`，与参考 SQL 用 `ROUND(..., 3)` 返回的数值类型不匹配，导致执行比对失败。

**事后复核结论**　固定重跑修订将转为文本的 `printf` 替换为 `ROUND`，保留三位小数的数值型阳性分子百分比（基线、修订与参考均返回 1 行）。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 聚合函数不同（预测 ['COUNT', 'SUM'] vs 参考 ['COUNT']）

### AST 子句级差异清单

- `聚合函数：预测 ['COUNT', 'SUM'] vs 参考 ['COUNT']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT printf('%.3f', 100.0 * SUM(label = '+') / COUNT(molecule_id)) AS percentage
FROM molecule;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "44.315"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT ROUND(CAST(COUNT(CASE WHEN T.label = '+' THEN T.molecule_id ELSE NULL END) AS REAL) * 100 / COUNT(T.molecule_id),3) FROM molecule t
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    44.315
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    "44.315"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    44.315
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　把将结果转为文本的 printf 改成 ROUND，保留阳性分子百分比。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT ROUND(100.0*SUM(label='+')/COUNT(molecule_id),3) AS percentage FROM molecule
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    44.315
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
