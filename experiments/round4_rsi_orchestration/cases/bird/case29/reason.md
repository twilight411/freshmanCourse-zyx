# BIRD case29 · D24-1142

**第 1142 题** · **european_football_2 · 欧洲足球比赛** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 european_football_2 E-R 图](../../erd/bird-european_football_2.svg)

**In the 2015–2016 season, how many games were played in the Italian Serie A league?**

**中文题干**　在 2015–2016 赛季，意大利甲级联赛共进行了多少场比赛？

**题目究竟想问啥**　统计 2015/2016 赛季意大利甲级联赛（Italy Serie A）共进行的比赛场次。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(*)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms），参考列 `COUNT(t2.id)`（1 行 / 去重 1 行 / 含 NULL=否 / 78 ms）。

原 SQL 额外连接了 `country` 表，并将联赛名拆分为国家 `'Italy'` 与 `l.name = 'Serie A'` 分别过滤。而实库中 `League.name` 存储的是带国家前缀的完整值 `'Italy Serie A'`，拆分过滤导致匹配 0 行，`COUNT(*)` 返回 0（参考值为 380）。

**事后复核结论**　固定重跑的修订改为直接匹配 `League.name` 中的完整枚举值 `'Italy Serie A'` 并保留 `'2015/2016'` 赛季条件，使结果与参考（1 行）对齐。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 无，多选 ['country']
- JOIN 连接键或连接路径与参考不一致
- SELECT 输出字段不同（模型多 无 / 漏 ['id']）
- 聚合目标列不同（预测 [] vs 参考 ['id']）
- WHERE 文本筛选值不同（模型 ['2015/2016', 'Italy', 'Serie A'] vs 参考 ['2015/2016', 'Italy Serie A']）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 无，多选 ['country']`
- `JOIN ON：预测 [(('country', 'id'), ('league', 'country_id')), (('league', 'id'), ('match', 'league_id'))] vs 参考 [(('league', 'id'), ('match', 'league_id'))]`
- `SELECT 列：模型独有 []；参考独有 ['id']`
- `WHERE 文本值：模型 ['2015/2016', 'Italy', 'Serie A'] vs 参考 ['2015/2016', 'Italy Serie A']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(*)
FROM "Match" AS m
JOIN League AS l ON m.league_id = l.id
JOIN Country AS c ON l.country_id = c.id
WHERE m.season = '2015/2016'
  AND c.name = 'Italy'
  AND l.name = 'Serie A';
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
SELECT COUNT(t2.id) FROM League AS t1 INNER JOIN Match AS t2 ON t1.id = t2.league_id WHERE t1.name = 'Italy Serie A' AND t2.season = '2015/2016'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    380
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
    380
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　查询联赛表中的完整枚举 Italy Serie A，保留 2015/2016 赛季条件。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT COUNT(m.id) FROM League l JOIN Match m ON m.league_id=l.id WHERE m.season='2015/2016' AND l.name='Italy Serie A'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    380
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
