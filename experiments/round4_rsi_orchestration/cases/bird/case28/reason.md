# BIRD case28 · D24-1036

**第 1036 题** · **european_football_2 · 欧洲足球比赛** · **challenging** · **incorrect** · **主因 Predicate & Filtering**

[查看 european_football_2 E-R 图](../../erd/bird-european_football_2.svg)

**List the long name of teams with above-average build-up play passing in 2012.**

**中文题干**　列出2012年进攻组织传球高于平均水平的球队全称。

**题目究竟想问啥**　列出 2012 年进攻组织传球（buildUpPlayPassing）高于 2012 年平均水平的球队全称（team_long_name）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数不同（预测 136 行，参考 128 行）（仅预测 8 行，仅参考 0 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `team_long_name`（136 行 / 去重 136 行 / 含 NULL=否 / 16 ms），参考列 `team_long_name`（128 行 / 去重 128 行 / 含 NULL=否 / 0 ms）。

原 SQL 在子查询计算 `AVG(buildUpPlayPassing)` 时漏掉了 `strftime('%Y', date) = '2012'` 年份筛选，且均值计算总体与参考的 2012 年可连接球队属性行及分母口径不一致。以全时段均值替代 2012 年均值后，预测多返回 8 支球队（136 行 vs 参考 128 行，overlap=128）。

**事后复核结论**　固定重跑的修订将均值输入与外层候选均限定为 2012 年且可连接的球队属性行，并保留该总体行数作为分母，使输出由 136 行对齐至参考的 128 行。

### 实库数据验证证据

- 修订查询返回 128 行 / 去重 128 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 筛选字段不同（模型用 无 / 参考用 ['id', 'team_api_id']）
- 聚合目标列不同（预测 ['buildupplaypassing'] vs 参考 ['buildupplaypassing', 'id']）
- 聚合函数不同（预测 ['AVG'] vs 参考 ['COUNT', 'SUM']）
- WHERE 文本筛选值不同（模型 ['%Y', '2012'] vs 参考 ['%Y', '%Y', '2012']）
- WHERE/HAVING 数值阈值不同（模型 [] vs 参考 ['1', '4']）
- NULL 值过滤条件不同（IS NOT NULL / IS NULL）
- 筛选比较运算符不同（预测 ['EQ', 'GT', 'IS_NULL'] vs 参考 ['EQ', 'GT']）
- 日期/时间解析或过滤方式不同
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同

### AST 子句级差异清单

- `WHERE 列：模型独有 []；参考独有 ['id', 'team_api_id']`
- `聚合函数：预测 ['AVG'] vs 参考 ['COUNT', 'SUM']`
- `WHERE 文本值：模型 ['%Y', '2012'] vs 参考 ['%Y', '%Y', '2012']`
- `WHERE 数值：模型 [] vs 参考 ['1', '4']`
- `NULL 过滤：预测=True vs 参考=False`
- `WHERE 运算符：预测 ['EQ', 'GT', 'IS_NULL'] vs 参考 ['EQ', 'GT']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT DISTINCT t.team_long_name
FROM Team AS t
JOIN Team_Attributes AS ta
  ON t.team_api_id = ta.team_api_id
WHERE strftime('%Y', ta.date) = '2012'
  AND ta.buildUpPlayPassing > (
      SELECT AVG(buildUpPlayPassing)
      FROM Team_Attributes
      WHERE buildUpPlayPassing IS NOT NULL
  );
```

真实执行共 **136** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Aberdeen"
  ],
  [
    "AC Ajaccio"
  ],
  [
    "Milan"
  ],
  [
    "UD Almería"
  ],
  [
    "Angers SCO"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT DISTINCT t4.team_long_name FROM Team_Attributes AS t3 INNER JOIN Team AS t4 ON t3.team_api_id = t4.team_api_id WHERE SUBSTR(t3.`date`, 1, 4) = '2012' AND t3.buildUpPlayPassing > ( SELECT CAST(SUM(t2.buildUpPlayPassing) AS REAL) / COUNT(t1.id) FROM Team AS t1 INNER JOIN Team_Attributes AS t2 ON t1.team_api_id = t2.team_api_id WHERE STRFTIME('%Y',t2.`date`) = '2012')
```

真实执行共 **128** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Aberdeen"
  ],
  [
    "AC Ajaccio"
  ],
  [
    "Milan"
  ],
  [
    "UD Almería"
  ],
  [
    "Angers SCO"
  ]
]
```

**差异行集合对比（仅预测有 8 行，仅参考有 0 行）**

仅原查询出现的行（样例）

```json
[
  [
    "1. FC Nürnberg"
  ],
  [
    "AJ Auxerre"
  ],
  [
    "AS Nancy-Lorraine"
  ],
  [
    "Dijon FCO"
  ],
  [
    "FC Lausanne-Sports"
  ]
]
```

仅参考答案出现的行（样例）

```json
[]
```

## 修订 SQL 与复跑结果

**调整做法**　把均值输入和外层候选都限定到 2012 年、可连接的球队属性行。分母保留该总体的行数。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
WITH cohort AS (SELECT t.team_long_name,a.buildUpPlayPassing FROM Team t JOIN Team_Attributes a USING (team_api_id) WHERE strftime('%Y',a.date)='2012') SELECT DISTINCT team_long_name FROM cohort WHERE buildUpPlayPassing>(SELECT 1.0*SUM(buildUpPlayPassing)/COUNT(*) FROM cohort)
```

真实执行共 **128** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Aberdeen"
  ],
  [
    "AC Ajaccio"
  ],
  [
    "Milan"
  ],
  [
    "UD Almería"
  ],
  [
    "Angers SCO"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
