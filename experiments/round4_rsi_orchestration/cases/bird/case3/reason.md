# BIRD case3 · D24-0070

**第 70 题** · **california_schools · 加州学校教育数据** · **simple** · **incorrect** · **主因 Schema Linking**

[查看 california_schools E-R 图](../../erd/bird-california_schools.svg)

**How many active and closed District Community Day Schools are there in the county of Alpine?**

**中文题干**　阿尔派恩县有多少所活跃和已关闭的地区社区日学校？

**题目究竟想问啥**　统计 Alpine 县中状态为 Active 或 Closed 的地区社区日学校（schools.SOC = 69）的数量。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`、`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(*)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms），参考列 `COUNT(School)`（1 行 / 去重 1 行 / 含 NULL=否 / 31 ms）。

原 SQL 将 'District Community Day Schools' 错误映射到 `schools.EdOpsName` 列，而实库验证显示该取值位于同表的 `SOCType` 列（参考采用对应编码条件 `SOC = 69`）。筛选列映射错误导致无匹配行，统计返回 0（参考为 2）。

**事后复核结论**　固定重跑修订改用 `SOC = 69` 表示地区社区日学校并保留县名与开闭状态条件后，结果与参考对齐。

### 实库数据验证证据

- 原审阅页证据。实库验证：'District Community Day Schools' 不在 schools.edopsname 中，而存在于同表的 ['SOCType'] 列（实证 Schema Linking 选错筛选列）。
- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- SELECT 输出字段不同（模型多 无 / 漏 ['school']）
- WHERE 筛选字段不同（模型用 ['edopsname'] / 参考用 ['soc']）
- 聚合目标列不同（预测 [] vs 参考 ['school']）
- WHERE 文本筛选值不同（模型 ['Active', 'Alpine', 'Closed'] vs 参考 ['Active', 'Alpine', 'Closed']）
- WHERE/HAVING 数值阈值不同（模型 [] vs 参考 ['69']）
- 筛选比较运算符不同（预测 ['EQ', 'In'] vs 参考 ['EQ']）
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同

### AST 子句级差异清单

- `SELECT 列：模型独有 []；参考独有 ['school']`
- `WHERE 列：模型独有 ['edopsname']；参考独有 ['soc']`
- `WHERE 文本值：模型 ['Active', 'Alpine', 'Closed'] vs 参考 ['Active', 'Alpine', 'Closed']`
- `WHERE 数值：模型 [] vs 参考 ['69']`
- `WHERE 运算符：预测 ['EQ', 'In'] vs 参考 ['EQ']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(*)
FROM schools
WHERE County = 'Alpine'
  AND StatusType IN ('Active', 'Closed')
  AND EdOpsName = 'District Community Day Schools';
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
SELECT COUNT(School) FROM schools WHERE (StatusType = 'Closed' OR StatusType = 'Active') AND SOC = 69 AND County = 'Alpine'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    2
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
    2
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　用 SOC=69 表示 District Community Day Schools，保留县和开闭状态条件。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT COUNT(School) FROM schools WHERE County='Alpine' AND StatusType IN ('Active','Closed') AND SOC=69
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    2
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
