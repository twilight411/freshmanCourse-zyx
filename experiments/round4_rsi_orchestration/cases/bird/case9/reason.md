# BIRD case9 · D24-0173

**第 173 题** · **financial · 银行客户与业务** · **challenging** · **incorrect** · **主因 Schema Linking**

[查看 financial E-R 图](../../erd/bird-financial.svg)

**How often does account number 3 request an account statement to be released? What was the aim of debiting 3539 in total?**

**中文题干**　账号 3 多久请求发布一次对账单？总共借记 3539 的目的是什么？

**题目究竟想问啥**　查询 3 号账户的对账单发行频率（account.frequency），以及该账户在 order 表中按支付目的（k_symbol）汇总总金额等于 3539 对应的支付目的（k_symbol）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`、`Analytical & Structural`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `statement_request_count`、`aim`（1 行 / 去重 1 行 / 含 NULL=否 / 1812 ms），参考列 `frequency`、`k_symbol`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 漏选 account 与 order 表而错查 trans 表，第一问误用 COUNT 统计 k_symbol = 'SLUZBY' 的条数（返回 13），而非读取 account.frequency（参考为 'POPLATEK MESICNE'）。第二问同样错查 trans 表且缺少 account_id = 3 约束及按用途汇总的 SUM 聚合，仅碰巧匹配到 'POJISTNE'。

**事后复核结论**　固定重跑将对账单频率改由 account 表读取，并在 order 表中按账户与支付目的聚合金额后筛选账户 3 且总额等于 3539 的记录，以纠正两问的表映射与聚合逻辑。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['account', 'order']，多选 ['trans']
- JOIN 连接键或连接路径与参考不一致
- SELECT 输出字段不同（模型多 ['account_id', 'amount', 'type'] / 漏 ['frequency']）
- WHERE 筛选字段不同（模型用 ['amount', 'k_symbol', 'type'] / 参考用 ['total_amount']）
- 聚合目标列不同（预测 [] vs 参考 ['amount']）
- GROUP BY 分组粒度不同（预测 无分组 vs 参考 ['account_id', 'k_symbol']）
- 聚合函数不同（预测 ['COUNT'] vs 参考 ['SUM']）
- WHERE 文本筛选值不同（模型 ['SLUZBY', 'VYDAJ'] vs 参考 []）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['account', 'order']，多选 ['trans']`
- `JOIN ON：预测 [] vs 参考 [(('', 'account_id'), ('account', 'account_id'))]`
- `SELECT 列：模型独有 ['account_id', 'amount', 'type']；参考独有 ['frequency']`
- `WHERE 列：模型独有 ['amount', 'k_symbol', 'type']；参考独有 ['total_amount']`
- `GROUP BY：预测 [] vs 参考 ['account_id', 'k_symbol']`
- `聚合函数：预测 ['COUNT'] vs 参考 ['SUM']`
- `WHERE 文本值：模型 ['SLUZBY', 'VYDAJ'] vs 参考 []`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT
  (SELECT COUNT(*) FROM trans WHERE account_id = 3 AND k_symbol = 'SLUZBY') AS statement_request_count,
  (SELECT k_symbol FROM trans WHERE type = 'VYDAJ' AND amount = 3539) AS aim;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    13,
    "POJISTNE"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT T1.frequency, T2.k_symbol FROM account AS T1 INNER JOIN (SELECT account_id, k_symbol, SUM(amount) AS total_amount FROM `order` GROUP BY account_id, k_symbol) AS T2 ON T1.account_id = T2.account_id WHERE T1.account_id = 3 AND T2.total_amount = 3539
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "POPLATEK MESICNE",
    "POJISTNE"
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    13,
    "POJISTNE"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "POPLATEK MESICNE",
    "POJISTNE"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　频率来自 account。订单按账户与用途聚合金额，筛选账户 3 的总额 3539。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT a.frequency, o.k_symbol FROM account a JOIN `order` o USING (account_id) WHERE a.account_id=3 GROUP BY a.account_id,a.frequency,o.k_symbol HAVING SUM(o.amount)=3539
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "POPLATEK MESICNE",
    "POJISTNE"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
