# BIRD case26 · D24-0887

**第 887 题** · **formula_1 · 一级方程式赛车** · **simple** · **incorrect** · **主因 Schema Linking**

[查看 formula_1 E-R 图](../../erd/bird-formula_1.svg)

**Name the races in year 2017 that are not hosted in year 2000.**

**中文题干**　列出 2017 年的比赛名称，这些比赛在 2000 年未举办过。

**题目究竟想问啥**　列出在 2017 年举办但 2000 年未举办过的比赛名称（races.name）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`、`Predicate & Filtering`

**执行现象**　行数不同（预测 9 行，参考 7 行）（仅预测 2 行，仅参考 0 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `name`（9 行 / 去重 9 行 / 含 NULL=否 / 0 ms），参考列 `name`（7 行 / 去重 7 行 / 含 NULL=否 / 0 ms）。

原 SQL 在 `NOT IN` 子查询中误用赛道主键 `races.circuitId` 而非比赛名称 `races.name` 进行跨年比对。由于 2000 年举办过但 2017 年更换了赛道的奥地利大奖赛和美国大奖赛对应不同赛道主键，二者被误判为未举办，导致多返回 2 行（9 行 vs 参考 7 行）。

**事后复核结论**　固定重跑的修订将判断 2000 年是否举办过的对比键改为赛事名称 `races.name`，执行结果由 9 行收敛至与参考一致的 7 行。

### 实库数据验证证据

- 修订查询返回 7 行 / 去重 7 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 筛选字段不同（模型用 ['circuitid'] / 参考用 ['name']）

### AST 子句级差异清单

- `WHERE 列：模型独有 ['circuitid']；参考独有 ['name']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT r.name
FROM races r
WHERE r.year = 2017
  AND r.circuitId NOT IN (
      SELECT r2000.circuitId
      FROM races r2000
      WHERE r2000.year = 2000
  );
```

真实执行共 **9** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Chinese Grand Prix"
  ],
  [
    "Bahrain Grand Prix"
  ],
  [
    "Russian Grand Prix"
  ],
  [
    "Azerbaijan Grand Prix"
  ],
  [
    "Austrian Grand Prix"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT name FROM races WHERE year = 2017 AND name NOT IN ( SELECT name FROM races WHERE year = 2000 )
```

真实执行共 **7** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Chinese Grand Prix"
  ],
  [
    "Bahrain Grand Prix"
  ],
  [
    "Russian Grand Prix"
  ],
  [
    "Azerbaijan Grand Prix"
  ],
  [
    "Singapore Grand Prix"
  ]
]
```

**差异行集合对比（仅预测有 2 行，仅参考有 0 行）**

仅原查询出现的行（样例）

```json
[
  [
    "Austrian Grand Prix"
  ],
  [
    "United States Grand Prix"
  ]
]
```

仅参考答案出现的行（样例）

```json
[]
```

## 修订 SQL 与复跑结果

**调整做法**　2000 和 2017 的赛事可能更换赛道，以赛事名判断 2000 年是否出现过。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT curr.name FROM races curr WHERE curr.year=2017 AND NOT EXISTS(SELECT 1 FROM races old WHERE old.year=2000 AND old.name=curr.name)
```

真实执行共 **7** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Chinese Grand Prix"
  ],
  [
    "Bahrain Grand Prix"
  ],
  [
    "Russian Grand Prix"
  ],
  [
    "Azerbaijan Grand Prix"
  ],
  [
    "Singapore Grand Prix"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
