# BIRD case4 · D24-0075

**第 75 题** · **california_schools · 加州学校教育数据** · **simple** · **incorrect** · **主因 Schema Linking**

[查看 california_schools E-R 图](../../erd/bird-california_schools.svg)

**What is the educational level name for the schools with Breakfast Provision 2 in county code 37? Indicate the name of the school.**

**中文题干**　县代码为 37 且提供早餐计划 2 的学校的教育级别名称是什么？请指明学校名称。

**题目究竟想问啥**　查询县代码为 37 且 NSLP 供应状态为 'Breakfast Provision 2' 的学校的教育级别名称（schools.EILName）和学校名称。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　行数同为 8，返回值或类型不同（仅预测 8 行，仅参考 8 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `School Name`、`School Type`（8 行 / 去重 8 行 / 含 NULL=否 / 16 ms），参考列 `EILName`、`School`（8 行 / 去重 8 行 / 含 NULL=否 / 15 ms）。

原 SQL 漏选 `schools` 表及 `CDSCode` 连接，用 frpm.`School Type`（返回 'Elementary Schools (Public)'）错误替代 `schools.EILName`（应为 'Elementary'），同时颠倒了两列的输出顺序。尽管返回行数同为 8 行，但列值与列序均不匹配导致零重合。

**事后复核结论**　固定重跑修订保留 `frpm` 上的资助项目与县代码筛选，通过 `CDSCode` 关联 `schools` 表并按题意投影 `EILName` 和校名后，与参考 8 行一致。

### 实库数据验证证据

- 修订查询返回 8 行 / 去重 8 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['schools']，多选 无
- JOIN 连接键或连接路径与参考不一致
- SELECT 输出字段不同（模型多 ['school name', 'school type'] / 漏 ['eilname', 'school']）
- WHERE 文本筛选值不同（模型 ['37', 'Breakfast Provision 2'] vs 参考 ['Breakfast Provision 2']）
- WHERE/HAVING 数值阈值不同（模型 [] vs 参考 ['37']）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['schools']，多选 无`
- `JOIN ON：预测 [] vs 参考 [(('frpm', 'cdscode'), ('schools', 'cdscode'))]`
- `SELECT 列：模型独有 ['school name', 'school type']；参考独有 ['eilname', 'school']`
- `WHERE 文本值：模型 ['37', 'Breakfast Provision 2'] vs 参考 ['Breakfast Provision 2']`
- `WHERE 数值：模型 [] vs 参考 ['37']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT `School Name`, `School Type`
FROM frpm
WHERE `County Code` = '37'
  AND `NSLP Provision Status` = 'Breakfast Provision 2';
```

真实执行共 **8** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Lemon Grove Academy for the Sciences and Humanities",
    "Elementary Schools (Public)"
  ],
  [
    "Monterey Heights Elementary",
    "Elementary Schools (Public)"
  ],
  [
    "Mt. Vernon Elementary",
    "Elementary Schools (Public)"
  ],
  [
    "San Altos Elementary",
    "Elementary Schools (Public)"
  ],
  [
    "San Miguel Elementary",
    "Elementary Schools (Public)"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT T2.EILName, T2.School FROM frpm AS T1 INNER JOIN schools AS T2 ON T1.CDSCode = T2.CDSCode WHERE T1.`NSLP Provision Status` = 'Breakfast Provision 2' AND T1.`County Code` = 37
```

真实执行共 **8** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Elementary",
    "Lemon Grove Academy for the Sciences and Humanities"
  ],
  [
    "Elementary",
    "Monterey Heights Elementary"
  ],
  [
    "Elementary",
    "Mt. Vernon Elementary"
  ],
  [
    "Elementary",
    "San Altos Elementary"
  ],
  [
    "Elementary",
    "San Miguel Elementary"
  ]
]
```

**差异行集合对比（仅预测有 8 行，仅参考有 8 行）**

仅原查询出现的行（样例）

```json
[
  [
    "La Costa Canyon High",
    "High Schools (Public)"
  ],
  [
    "Lemon Grove Academy for the Sciences and Humanities",
    "Elementary Schools (Public)"
  ],
  [
    "Monterey Heights Elementary",
    "Elementary Schools (Public)"
  ],
  [
    "Mt. Vernon Elementary",
    "Elementary Schools (Public)"
  ],
  [
    "San Altos Elementary",
    "Elementary Schools (Public)"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "Elementary",
    "Lemon Grove Academy for the Sciences and Humanities"
  ],
  [
    "Elementary",
    "Monterey Heights Elementary"
  ],
  [
    "Elementary",
    "Mt. Vernon Elementary"
  ],
  [
    "Elementary",
    "San Altos Elementary"
  ],
  [
    "Elementary",
    "San Miguel Elementary"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　资助项目和县代码仍由 frpm 筛选。通过 CDSCode 绑定 schools，按题意投影学段和校名。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT s.EILName, s.School FROM schools s JOIN frpm f USING (CDSCode) WHERE f.`County Code`=37 AND f.`NSLP Provision Status`='Breakfast Provision 2'
```

真实执行共 **8** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Elementary",
    "Lemon Grove Academy for the Sciences and Humanities"
  ],
  [
    "Elementary",
    "Monterey Heights Elementary"
  ],
  [
    "Elementary",
    "Mt. Vernon Elementary"
  ],
  [
    "Elementary",
    "San Altos Elementary"
  ],
  [
    "Elementary",
    "San Miguel Elementary"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
