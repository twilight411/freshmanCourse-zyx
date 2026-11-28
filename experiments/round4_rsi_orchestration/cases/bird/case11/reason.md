# BIRD case11 · D24-0192

**第 192 题** · **financial · 银行客户与业务** · **moderate** · **incorrect** · **主因 Predicate & Filtering**

[查看 financial E-R 图](../../erd/bird-financial.svg)

**What is the average amount of loan which are still on running contract with statement issuance after each transaction?**

**中文题干**　处于运行合同状态（状态为 'C' 或 'D'）且每次交易后发送账单的贷款的平均金额是多少？

**题目究竟想问啥**　计算处于运行合同状态（loan.status IN ('C', 'D')）且每次交易后发送账单（account.frequency = 'POPLATEK PO OBRATU'）的贷款平均金额。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `AVG(loan.amount)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms），参考列 `AVG(T2.amount)`（1 行 / 去重 1 行 / 含 NULL=否 / 16 ms）。

原 SQL 在 WHERE 条件中仅用等值条件筛选了 loan.status = 'C'，遗漏了 Evidence 中同样属于 running contract 的 status = 'D'。符合条件的贷款样本不全，导致平均贷款金额出现偏差（预测 195839.33 vs 参考 192836.57）。

**事后复核结论**　固定重跑在保持账户账单频率筛选不变的基础上，将状态 'D' 补入贷款状态筛选后再求平均金额，以补全运行合同样本。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 文本筛选值不同（模型 ['C', 'POPLATEK PO OBRATU'] vs 参考 ['C', 'D', 'POPLATEK PO OBRATU']）
- 筛选比较运算符不同（预测 ['EQ'] vs 参考 ['EQ', 'In']）

### AST 子句级差异清单

- `WHERE 文本值：模型 ['C', 'POPLATEK PO OBRATU'] vs 参考 ['C', 'D', 'POPLATEK PO OBRATU']`
- `WHERE 运算符：预测 ['EQ'] vs 参考 ['EQ', 'In']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT AVG(loan.amount)
FROM loan
JOIN account ON loan.account_id = account.account_id
WHERE loan.status = 'C'
  AND account.frequency = 'POPLATEK PO OBRATU';
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    195839.33333333334
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT AVG(T2.amount) FROM account AS T1 INNER JOIN loan AS T2 ON T1.account_id = T2.account_id WHERE T2.status IN ('C', 'D') AND T1.frequency = 'POPLATEK PO OBRATU'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    192836.57142857142
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    195839.33333333334
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    192836.57142857142
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　把 D 状态补到贷款筛选中。保持账户频率不变，再求符合条件贷款金额均值。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT AVG(l.amount) FROM loan l JOIN account a USING (account_id) WHERE l.status IN ('C','D') AND a.frequency='POPLATEK PO OBRATU'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    192836.57142857142
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
