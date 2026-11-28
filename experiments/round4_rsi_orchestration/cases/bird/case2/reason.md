# BIRD case2 · D24-0022

**第 22 题** · **california_schools · 加州学校教育数据** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 california_schools E-R 图](../../erd/bird-california_schools.svg)

**Which school in Contra Costa has the highest number of test takers?**

**中文题干**　Contra Costa 哪所学校的考生人数最多？

**题目究竟想问啥**　查询 Contra Costa 县 SAT 考生人数最多的学校名称。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `sname`（1 行 / 去重 1 行 / 含 NULL=是 / 0 ms），参考列 `sname`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 直接按考生人数排序。县或学区级汇总行的 sname 为 NULL，且考生数更高，因此排在学校记录前面。实际返回 NULL，参考返回 Dougherty Valley High。

**原审阅页事后复核结论（模型错误 · 空值条件）**

最高值对应的学校名可为空；题目要学校，因此先排除空学校名。

### 实库数据验证证据

- 原审阅页证据。执行结果证实：模型输出包含 NULL，而参考结果已排除 NULL。
- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 筛选字段不同（模型用 无 / 参考用 ['sname']）
- NULL 值过滤条件不同（IS NOT NULL / IS NULL）
- 筛选比较运算符不同（预测 ['EQ'] vs 参考 ['EQ', 'IS_NULL']）
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同
- 空值口径歧义：题干未提排除 NULL，但参考与模型对 NULL 处理不同

### AST 子句级差异清单

- `WHERE 列：模型独有 []；参考独有 ['sname']`
- `NULL 过滤：预测=False vs 参考=True`
- `WHERE 运算符：预测 ['EQ'] vs 参考 ['EQ', 'IS_NULL']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT sname
FROM satscores
WHERE cname = 'Contra Costa'
ORDER BY NumTstTakr DESC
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
SELECT sname FROM satscores WHERE cname = 'Contra Costa' AND sname IS NOT NULL ORDER BY NumTstTakr DESC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Dougherty Valley High"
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
    "Dougherty Valley High"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　考生最多的对象必须是学校。在排序前剔除 sname 为空的非学校记录。

**修订来源**　审阅页保留的人工 SQL。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT sname FROM satscores
WHERE cname = 'Contra Costa' AND sname IS NOT NULL
ORDER BY NumTstTakr DESC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Dougherty Valley High"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
