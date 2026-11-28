# BIRD case6 · D24-0089

**第 89 题** · **financial · 银行客户与业务** · **moderate** · **incorrect** · **主因 Predicate & Filtering**

[查看 financial E-R 图](../../erd/bird-financial.svg)

**How many accounts who choose issuance after transaction are staying in East Bohemia region?**

**中文题干**　选择交易后付款且在东波希米亚地区的账户有多少个？

**题目究竟想问啥**　统计位于东波希米亚地区（district.A3='east Bohemia'）且选择交易后结账（account.frequency='POPLATEK PO OBRATU'）的账户数量。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(*)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms），参考列 `COUNT(T2.account_id)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

WHERE 条件中将 `district.A3` 写成 `'East Bohemia'`，而实库存储值为首字母小写的 `'east Bohemia'`，SQLite 区分大小写导致过滤命中为空（预测 0 vs 参考 13）。

**原审阅页事后复核结论（模型错误 · 数据库取值大小写）**

题目写 East Bohemia，但 district.A3 实际存的是 east Bohemia。模型沿用题目写法，SQLite 字符串等值比较区分大小写，因而得到 0；这是取值匹配问题，不能仅凭此例判断模型不懂题意。

### 实库数据验证证据

- 原审阅页证据。实库验证：district.a3 中不存在 'East Bohemia'，实际存储为 'east Bohemia'（大小写不符导致漏筛）。
- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 本次按大小写分别分组复核，匹配到的存储值仅有 `east Bohemia`，共有 11 条地区记录。原 SQL 计得 0 个账户，修订与参考均计得 13 个。

### 细粒度错因拆解

- SELECT 输出字段不同（模型多 无 / 漏 ['account_id']）
- 聚合目标列不同（预测 [] vs 参考 ['account_id']）
- WHERE 文本筛选值不同（模型 ['East Bohemia', 'POPLATEK PO OBRATU'] vs 参考 ['POPLATEK PO OBRATU', 'east Bohemia']）

### AST 子句级差异清单

- `SELECT 列：模型独有 []；参考独有 ['account_id']`
- `WHERE 文本值：模型 ['East Bohemia', 'POPLATEK PO OBRATU'] vs 参考 ['POPLATEK PO OBRATU', 'east Bohemia']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(*)
FROM account AS a
JOIN district AS d ON a.district_id = d.district_id
WHERE a.frequency = 'POPLATEK PO OBRATU'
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
SELECT COUNT(T2.account_id) FROM district AS T1 INNER JOIN account AS T2 ON T1.district_id = T2.district_id WHERE T1.A3 = 'east Bohemia' AND T2.frequency = 'POPLATEK PO OBRATU'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    13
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
    13
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　把 East Bohemia 改为库内的 east Bohemia。保留账户频率条件和地区连接。

**修订来源**　审阅页保留的人工 SQL。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT COUNT(a.account_id) FROM account AS a
JOIN district AS d ON a.district_id = d.district_id
WHERE a.frequency = 'POPLATEK PO OBRATU' AND d.A3 = 'east Bohemia'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    13
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
