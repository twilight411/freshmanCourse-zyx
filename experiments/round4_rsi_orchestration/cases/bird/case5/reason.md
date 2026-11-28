# BIRD case5 · D24-0077

**第 77 题** · **california_schools · 加州学校教育数据** · **moderate** · **incorrect** · **主因 Schema Linking**

[查看 california_schools E-R 图](../../erd/bird-california_schools.svg)

**Which schools served a grade span of Kindergarten to 9th grade in the county of Los Angeles and what is its Percent (%) Eligible FRPM (Ages 5-17)?**

**中文题干**　洛杉矶县中哪些学校服务的年级跨度从幼儿园到 9 年级？其 5 至 17 岁符合 FRPM 资格的百分比是多少？

**题目究竟想问啥**　查询洛杉矶县服务年级跨度为 K-9（schools.GSserved = 'K-9'）的学校名称，以及按公式计算的 5-17 岁符合 FRPM 资格百分比。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`、`Predicate & Filtering`、`Analytical & Structural`

**执行现象**　行数不同（预测 0 行，参考 2 行）（仅预测 0 行，仅参考 2 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `School Name`、`Percent (%) Eligible FRPM (Ages 5-17)`（0 行 / 去重 0 行 / 含 NULL=否 / 0 ms），参考列 `School`、`` T1.`FRPM Count (Ages 5-17)` * 100 / T1.`Enrollment (Ages 5-17)` ``（2 行 / 去重 2 行 / 含 NULL=否 / 15 ms）。

原 SQL 未关联 `schools` 表，改用 `frpm` 表的 `Low Grade = 'K'` 与 `High Grade = '9'` 替代 `schools.GSserved = 'K-9'`，导致返回 0 行（参考 2 行）。同时原 SQL 直接选取了 0~1 小数列 `Percent (%) Eligible FRPM (Ages 5-17)`，未按 Evidence 公式乘 100 计算百分比。

**事后复核结论**　固定重跑修订通过 `CDSCode` 连接 `schools` 表改用 `schools.GSserved` 筛选 K-9，并按 `frpm` 的人数与入学数计算百分比后，结果由 0 行变为 2 行并与参考一致。

### 实库数据验证证据

- 修订查询返回 2 行 / 去重 2 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['schools']，多选 无
- JOIN 连接键或连接路径与参考不一致
- SELECT 输出字段不同（模型多 ['percent (%) eligible frpm (ages 5-17)', 'school name'] / 漏 ['enrollment (ages 5-17)', 'frpm count (ages 5-17)', 'school']）
- WHERE 筛选字段不同（模型用 ['county name', 'high grade', 'low grade'] / 参考用 ['county', 'gsserved']）
- 输出数值计算/类型转换表达式不同（如整除精度、比例公式或 CASE）
- WHERE 文本筛选值不同（模型 ['9', 'K', 'Los Angeles'] vs 参考 ['K-9', 'Los Angeles']）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['schools']，多选 无`
- `JOIN ON：预测 [] vs 参考 [(('frpm', 'cdscode'), ('schools', 'cdscode'))]`
- `SELECT 列：模型独有 ['percent (%) eligible frpm (ages 5-17)', 'school name']；参考独有 ['enrollment (ages 5-17)', 'frpm count (ages 5-17)', 'school']`
- `WHERE 列：模型独有 ['county name', 'high grade', 'low grade']；参考独有 ['county', 'gsserved']`
- `WHERE 文本值：模型 ['9', 'K', 'Los Angeles'] vs 参考 ['K-9', 'Los Angeles']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT `School Name`, `Percent (%) Eligible FRPM (Ages 5-17)`
FROM frpm
WHERE `County Name` = 'Los Angeles'
  AND `Low Grade` = 'K'
  AND `High Grade` = '9';
```

真实执行共 **0** 行，以下为前 5 行以内的样例。

```json
[]
```

### 参考答案 SQL（Gold）

```sql
SELECT T2.School, T1.`FRPM Count (Ages 5-17)` * 100 / T1.`Enrollment (Ages 5-17)` FROM frpm AS T1 INNER JOIN schools AS T2 ON T1.CDSCode = T2.CDSCode WHERE T2.County = 'Los Angeles' AND T2.GSserved = 'K-9'
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "White Oak Elementary",
    3.755868544600939
  ],
  [
    "The Accelerated",
    97.63888888888889
  ]
]
```

**差异行集合对比（仅预测有 0 行，仅参考有 2 行）**

仅原查询出现的行（样例）

```json
[]
```

仅参考答案出现的行（样例）

```json
[
  [
    "The Accelerated",
    97.63888888888889
  ],
  [
    "White Oak Elementary",
    3.755868544600939
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　用 schools.GSserved 判断 K-9，按 frpm 的人数和入学数计算百分比。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT s.School, 100*f.`FRPM Count (Ages 5-17)`/f.`Enrollment (Ages 5-17)` AS rate FROM schools s JOIN frpm f USING (CDSCode) WHERE s.County='Los Angeles' AND s.GSserved='K-9'
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "White Oak Elementary",
    3.755868544600939
  ],
  [
    "The Accelerated",
    97.63888888888889
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
