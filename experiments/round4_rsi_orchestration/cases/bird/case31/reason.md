# BIRD case31 · D24-1178

**第 1178 题** · **thrombosis_prediction · 血栓临床检验记录** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 thrombosis_prediction E-R 图](../../erd/bird-thrombosis_prediction.svg)

**What was the gender of the first AORTITIS diagnosed patient?**

**中文题干**　第一位被诊断为主动脉炎（AORTITIS）的患者的性别是什么？

**题目究竟想问啥**　查询首位被诊断为主动脉炎（Patient.Diagnosis = 'AORTITIS'，按非空 `First Date` 最早排序）的患者的性别（Patient.SEX）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `SEX`（1 行 / 去重 1 行 / 含 NULL=否 / 15 ms），参考列 `SEX`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 虽按 `First Date` 升序取首条，但未过滤 `First Date` 为空的记录。由于 SQLite 升序排序会将 `NULL` 排在最前，查询误取了日期为空的男性患者 `[['M']]`，而非参考结果 `[['F']]`。

**事后复核结论**　固定重跑的修订在 `Patient.Diagnosis = 'AORTITIS'` 之外补充了 `First Date IS NOT NULL` 过滤，再按最早日期升序取第一条，修订后返回 1 行并与参考行数一致。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 筛选字段不同（模型用 无 / 参考用 ['first date']）
- NULL 值过滤条件不同（IS NOT NULL / IS NULL）
- 筛选比较运算符不同（预测 ['EQ'] vs 参考 ['EQ', 'IS_NULL']）
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同

### AST 子句级差异清单

- `WHERE 列：模型独有 []；参考独有 ['first date']`
- `NULL 过滤：预测=False vs 参考=True`
- `WHERE 运算符：预测 ['EQ'] vs 参考 ['EQ', 'IS_NULL']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT SEX
FROM Patient
WHERE Diagnosis = 'AORTITIS'
ORDER BY `First Date` ASC
LIMIT 1;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "M"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT SEX FROM Patient WHERE Diagnosis = 'AORTITIS' AND `First Date` IS NOT NULL ORDER BY `First Date` ASC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "F"
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    "M"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "F"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　要求最早实际日期，先过滤 First Date 为空的 AORTITIS 记录，再升序选第一条。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT p.SEX FROM Patient p WHERE p.Diagnosis='AORTITIS' AND p.`First Date` IS NOT NULL ORDER BY p.`First Date` LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "F"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
