# BIRD case32 · D24-1196

**第 1196 题** · **thrombosis_prediction · 血栓临床检验记录** · **simple** · **incorrect** · **主因 Analytical & Structural**

[查看 thrombosis_prediction E-R 图](../../erd/bird-thrombosis_prediction.svg)

**What is the most common sign of patients with SLE disease?**

**中文题干**　系统性红斑狼疮（SLE）患者最常见的症状是什么？

**题目究竟想问啥**　找出系统性红斑狼疮（SLE）患者在临床检查中最常出现的症状（Symptoms）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`、`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `Symptoms`（1 行 / 去重 1 行 / 含 NULL=是 / 16 ms），参考列 `Symptoms`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 按症状统计频次时使用 `COUNT(*)` 且未排除 `Symptoms IS NOT NULL`，导致空值分组计为最大频次并返回 `[[None]]`。参考 SQL 则使用 `COUNT(Symptoms)` 自动忽略空值，返回 `[['CNS lupus']]`。

**事后复核结论**　固定重跑的修订先排除 `Symptoms` 为空的记录，再按非空症状频次降序取首条，使输出恢复为 1 行（与参考一致）。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 聚合目标列不同（预测 [] vs 参考 ['symptoms']）
- 排序或截断（ORDER BY / LIMIT）不同（预测 LIMIT=1 vs 参考 LIMIT=1）

### AST 子句级差异清单

- `ORDER/LIMIT：预测 LIMIT=1 vs 参考 LIMIT=1`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT Symptoms
FROM Examination
WHERE Diagnosis = 'SLE'
GROUP BY Symptoms
ORDER BY COUNT(*) DESC
LIMIT 1;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    null
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT Symptoms FROM Examination WHERE Diagnosis = 'SLE' GROUP BY Symptoms ORDER BY COUNT(Symptoms) DESC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "CNS lupus"
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    null
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "CNS lupus"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　空值不应成为最常见症状。先排除空症状，按非空 Symptoms 的频次降序排序。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT e.Symptoms FROM Examination e WHERE e.Diagnosis='SLE' AND e.Symptoms IS NOT NULL GROUP BY e.Symptoms ORDER BY COUNT(e.Symptoms) DESC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "CNS lupus"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
