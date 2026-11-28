# BIRD case30 · D24-1143

**第 1143 题** · **european_football_2 · 欧洲足球比赛** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 european_football_2 E-R 图](../../erd/bird-european_football_2.svg)

**What was the highest score of the home team in the Netherlands Eredivisie league?**

**中文题干**　荷兰足球甲级联赛中主队取得的最高比分是多少？

**题目究竟想问啥**　查询荷兰足球甲级联赛（Netherlands Eredivisie）历史上主队单场取得的最高进球数。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `highest_home_team_score`（1 行 / 去重 1 行 / 含 NULL=是 / 0 ms），参考列 `MAX(t2.home_team_goal)`（1 行 / 去重 1 行 / 含 NULL=否 / 78 ms）。

原 SQL 多连接了 `country` 表并拆分为 `c.name = 'Netherlands' AND l.name = 'Eredivisie'` 过滤，而实库中 `League.name` 存储为完整枚举 `'Netherlands Eredivisie'`。条件未能命中任何比赛记录，导致 `MAX(home_team_goal)` 返回 `NULL`（参考值为 10）。

**事后复核结论**　固定重跑的修订改用 `'Netherlands Eredivisie'` 定位联赛，再通过 `league_id` 关联赛事求主队最大进球数，执行返回 1 行并与参考一致。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 无，多选 ['country']
- JOIN 连接键或连接路径与参考不一致
- WHERE 文本筛选值不同（模型 ['Eredivisie', 'Netherlands'] vs 参考 ['Netherlands Eredivisie']）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 无，多选 ['country']`
- `JOIN ON：预测 [(('country', 'id'), ('match', 'country_id')), (('league', 'id'), ('match', 'league_id'))] vs 参考 [(('league', 'id'), ('match', 'league_id'))]`
- `WHERE 文本值：模型 ['Eredivisie', 'Netherlands'] vs 参考 ['Netherlands Eredivisie']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT MAX(m.home_team_goal) AS highest_home_team_score
FROM "Match" m
JOIN Country c ON m.country_id = c.id
JOIN League l ON m.league_id = l.id
WHERE c.name = 'Netherlands'
  AND l.name = 'Eredivisie';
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
SELECT MAX(t2.home_team_goal) FROM League AS t1 INNER JOIN Match AS t2 ON t1.id = t2.league_id WHERE t1.name = 'Netherlands Eredivisie'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    10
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
    10
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　使用 Netherlands Eredivisie 定位联赛，通过 league_id 找对应赛事的主队最大进球数。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT MAX(m.home_team_goal) FROM Match m JOIN League l ON m.league_id=l.id WHERE l.name='Netherlands Eredivisie'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    10
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
