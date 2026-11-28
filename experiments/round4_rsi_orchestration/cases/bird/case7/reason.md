# BIRD case7 · D24-0093

**第 93 题** · **financial · 银行客户与业务** · **moderate** · **incorrect** · **主因 Predicate & Filtering**

[查看 financial E-R 图](../../erd/bird-financial.svg)

**How many male customers who are living in North Bohemia have average salary greater than 8000?**

**中文题干**　居住在北部波希米亚且平均工资高于 8000 的男性客户有多少？

**题目究竟想问啥**　统计居住在北波希米亚地区（district.A3='north Bohemia'）且所在地区平均工资大于 8000（district.A11>8000）的男性客户数量。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(*)`（1 行 / 去重 1 行 / 含 NULL=否 / 15 ms），参考列 `COUNT(T1.client_id)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 在 WHERE 条件中将地区值写为 'North Bohemia'，与实库 district.A3 实际存储的 'north Bohemia' 大小写不匹配。在 SQLite 区分大小写的精确比较下该条件筛空，导致计数结果为 0（参考为 280）。

**事后复核结论**　固定重跑将地区字面量修订为实库存储值 'north Bohemia'，同时保留男性与平均工资高于 8000 的筛选条件，以消除大小写不符造成的漏筛。

### 实库数据验证证据

- 原审阅页证据。实库验证：district.a3 中不存在 'North Bohemia'，实际存储为 'north Bohemia'（大小写不符导致漏筛）。
- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- SELECT 输出字段不同（模型多 无 / 漏 ['client_id']）
- 聚合目标列不同（预测 [] vs 参考 ['client_id']）
- WHERE 文本字面量大小写不匹配（模型 ['M', 'North Bohemia'] vs 参考 ['M', 'north Bohemia']）

### AST 子句级差异清单

- `SELECT 列：模型独有 []；参考独有 ['client_id']`
- `WHERE 大小写：模型 ['M', 'North Bohemia'] vs 参考 ['M', 'north Bohemia']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(*)
FROM client AS c
JOIN district AS d ON c.district_id = d.district_id
WHERE c.gender = 'M'
  AND d.A3 = 'North Bohemia'
  AND d.A11 > 8000;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    0
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT COUNT(T1.client_id) FROM client AS T1 INNER JOIN district AS T2 ON T1.district_id = T2.district_id WHERE T1.gender = 'M' AND T2.A3 = 'north Bohemia' AND T2.A11 > 8000
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    280
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    0
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    280
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　使用 north Bohemia，保留男性和平均工资门槛。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT COUNT(c.client_id) FROM client c JOIN district d USING (district_id) WHERE c.gender='M' AND d.A3='north Bohemia' AND d.A11>8000
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    280
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
