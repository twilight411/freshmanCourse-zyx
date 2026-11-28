# BIRD case8 · D24-0137

**第 137 题** · **financial · 银行客户与业务** · **moderate** · **incorrect** · **主因 Predicate & Filtering**

[查看 financial E-R 图](../../erd/bird-financial.svg)

**How many accounts have running contracts in Branch location 1?**

**中文题干**　在分行位置 1，有多少账户拥有正在运行的合同？

**题目究竟想问啥**　统计分行位置 1（district_id = 1）中拥有运行中贷款合同（status 为 'C' 或 'D'）的账户数量。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(DISTINCT a.account_id)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms），参考列 `COUNT(T1.account_id)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 在 WHERE 条件中仅筛选了 l.status = 'C'，遗漏了 Evidence 中同样界定为运行中合同的 status = 'D'，导致少计 4 个账户（预测 43 vs 参考 47）。AST 对比还显示原查询漏选 district 表并使用了 DISTINCT，但造成计数偏差的直接原因是状态值覆盖不全。

**事后复核结论**　固定重跑按 Evidence 将 status 的 'C' 与 'D' 一并纳入筛选，并保留地区 1 的账户约束，以补齐遗漏的运行中合同。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['district']，多选 无
- JOIN 连接键或连接路径与参考不一致
- DISTINCT 去重逻辑不一致（模型多加去重）
- WHERE 文本筛选值不同（模型 ['C'] vs 参考 ['C', 'D']）
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['district']，多选 无`
- `JOIN ON：预测 [(('account', 'account_id'), ('loan', 'account_id'))] vs 参考 [(('account', 'account_id'), ('loan', 'account_id')), (('account', 'district_id'), ('district', 'district_id'))]`
- `DISTINCT：预测=True vs 参考=False`
- `WHERE 文本值：模型 ['C'] vs 参考 ['C', 'D']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(DISTINCT a.account_id)
FROM account AS a
JOIN loan AS l ON a.account_id = l.account_id
WHERE a.district_id = 1
  AND l.status = 'C';
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    43
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT COUNT(T1.account_id) FROM account AS T1 INNER JOIN district AS T2 ON T1.district_id = T2.district_id INNER JOIN loan AS T3 ON T1.account_id = T3.account_id WHERE T1.district_id = 1 AND (T3.status = 'C' OR T3.status = 'D')
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    47
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    43
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    47
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　按 Evidence 同时纳入 C 和 D，保留地区 1 的账户约束。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT COUNT(a.account_id) FROM loan l JOIN account a USING (account_id) WHERE a.district_id=1 AND l.status IN ('C','D')
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    47
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
