# BIRD case27 · D24-1022

**第 1022 题** · **european_football_2 · 欧洲足球比赛** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 european_football_2 E-R 图](../../erd/bird-european_football_2.svg)

**What is the preferred foot when attacking of the player with the lowest potential?**

**中文题干**　潜力最低的球员在进攻时的惯用脚是哪只？

**题目究竟想问啥**　查询 Player_Attributes 表中潜力值（potential）最低的球员在进攻时的惯用脚（preferred_foot）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `preferred_foot`（1 行 / 去重 1 行 / 含 NULL=是 / 141 ms），参考列 `preferred_foot`（1 行 / 去重 1 行 / 含 NULL=否 / 125 ms）。

原 SQL 按 `potential` 升序取最小值时未添加 `WHERE potential IS NOT NULL` 过滤。由于 SQLite 在 `ASC` 排序中会将 `NULL` 排在最前，预测返回了包含空值的 `[[None]]`，而参考结果为 `[['right']]`。

**事后复核结论**　固定重跑的修订在排序前显式剔除了 `potential` 未知的记录，仅针对本题求最小有效潜力值的升序极值场景消除 `NULL` 置顶干扰（并非在所有查询中默认过滤 `NULL`），修订后返回 1 行并与参考口径一致。

### 实库数据验证证据

- 原审阅页证据。执行结果证实：模型输出包含 NULL，而参考结果已排除 NULL。
- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 筛选字段不同（模型用 无 / 参考用 ['potential']）
- NULL 值过滤条件不同（IS NOT NULL / IS NULL）
- 筛选比较运算符不同（预测 [] vs 参考 ['IS_NULL']）
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同
- 空值口径歧义：题干未提排除 NULL，但参考与模型对 NULL 处理不同

### AST 子句级差异清单

- `WHERE 列：模型独有 []；参考独有 ['potential']`
- `NULL 过滤：预测=False vs 参考=True`
- `WHERE 运算符：预测 [] vs 参考 ['IS_NULL']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT preferred_foot
FROM Player_Attributes
ORDER BY potential ASC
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
SELECT preferred_foot FROM Player_Attributes WHERE potential IS NOT NULL ORDER BY potential ASC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "right"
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
    "right"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　先剔除潜力未知的记录，再排序取球员偏好脚。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT p.preferred_foot FROM Player_Attributes p WHERE p.potential IS NOT NULL ORDER BY p.potential ASC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "right"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
