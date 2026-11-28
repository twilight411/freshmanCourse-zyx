# BIRD case10 · D24-0190

**第 190 题** · **financial · 银行客户与业务** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 financial E-R 图](../../erd/bird-financial.svg)

**How many clients who were born in 1920 stay in east Bohemia?**

**中文题干**　有多少出生于 1920 年的客户居住在东波希米亚？

**题目究竟想问啥**　统计出生于 1920 年且居住在东波希米亚地区（district.A3 = 'east Bohemia'）的客户人数。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(*)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms），参考列 `COUNT(T1.client_id)`（1 行 / 去重 1 行 / 含 NULL=否 / 16 ms）。

原 SQL 在 WHERE 条件中将地区值误写为 d.A3 = 'East Bohemia'，而实库 district.A3 实际存储为 'east Bohemia'。由于大小写不匹配导致筛空，原查询返回 0（参考为 6）。

**事后复核结论**　固定重跑将地区字面量修正为 'east Bohemia'，同时保留按 birth_date 筛选 1920 年的条件，以解决大小写不一致导致的漏筛。

### 实库数据验证证据

- 原审阅页证据。实库验证：district.a3 中不存在 'East Bohemia'，实际存储为 'east Bohemia'（大小写不符导致漏筛）。
- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- SELECT 输出字段不同（模型多 无 / 漏 ['client_id']）
- 聚合目标列不同（预测 [] vs 参考 ['client_id']）
- WHERE 文本字面量大小写不匹配（模型 ['%Y', '1920', 'East Bohemia'] vs 参考 ['%Y', '1920', 'east Bohemia']）

### AST 子句级差异清单

- `SELECT 列：模型独有 []；参考独有 ['client_id']`
- `WHERE 大小写：模型 ['%Y', '1920', 'East Bohemia'] vs 参考 ['%Y', '1920', 'east Bohemia']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(*)
FROM client c
JOIN district d ON c.district_id = d.district_id
WHERE strftime('%Y', c.birth_date) = '1920'
  AND d.A3 = 'East Bohemia';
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
SELECT COUNT(T1.client_id) FROM client AS T1 INNER JOIN district AS T2 ON T1.district_id = T2.district_id WHERE STRFTIME('%Y', T1.birth_date) = '1920' AND T2.A3 = 'east Bohemia'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    6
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
    6
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　将地区改为 east Bohemia，仍按 birth_date 的 1920 年筛选。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT COUNT(c.client_id) FROM client c JOIN district d USING (district_id) WHERE strftime('%Y',c.birth_date)='1920' AND d.A3='east Bohemia'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    6
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
