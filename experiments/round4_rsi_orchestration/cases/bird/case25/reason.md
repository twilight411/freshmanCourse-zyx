# BIRD case25 · D24-0866

**第 866 题** · **formula_1 · 一级方程式赛车** · **moderate** · **incorrect** · **主因 Schema Linking**

[查看 formula_1 E-R 图](../../erd/bird-formula_1.svg)

**Who was the player that got the lap time of 0:01:27 in the race No. 161? Show his introduction website.**

**中文题干**　哪位车手在第 161 号比赛中创造了 0:01:27 的单圈时间？请显示其介绍网站。

**题目究竟想问啥**　查询在第 161 号比赛（raceId = 161）中跑出 1 分 27 秒区间单圈时间（lapTimes.time LIKE '1:27%'）的所有去重车手姓名（forename, surname）及其介绍网站（drivers.url）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　输出列数不同（预测 1 列，参考 3 列）（仅预测 9 行，仅参考 9 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `url`（9 行 / 去重 9 行 / 含 NULL=否 / 16 ms），参考列 `forename`、`surname`、`url`（9 行 / 去重 9 行 / 含 NULL=否 / 0 ms）。

原 SQL 仅投影了 `drivers.url` 一列，漏选了题干“Who was the player”要求的车手姓名列 `drivers.forename` 和 `drivers.surname`。虽然筛选出的 9 行实体与参考一致（`col_subset=True`），但输出列数不足（1 列 vs 参考 3 列）导致结果不匹配。

**事后复核结论**　固定重跑的修订在保留原有赛事和圈速筛选条件的同时，补齐了 `forename`、`surname` 和 `url` 三列投影，使结果保持 9 行并与参考结构对齐。

### 实库数据验证证据

- 修订查询返回 9 行 / 去重 9 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- SELECT 输出列数不同（预测 1 列 vs 参考 3 列）
- 输出列范围歧义：核心答案值已包含，但返回列数与参考 SQL 不一致

### AST 子句级差异清单

- `SELECT 列数：预测 1 vs 参考 3`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT DISTINCT drivers.url
FROM lapTimes
JOIN drivers ON lapTimes.driverId = drivers.driverId
WHERE lapTimes.raceId = 161
  AND lapTimes.time LIKE '1:27%';
```

真实执行共 **9** 行，以下为前 5 行以内的样例。

```json
[
  [
    "http://en.wikipedia.org/wiki/David_Coulthard"
  ],
  [
    "http://en.wikipedia.org/wiki/Jarno_Trulli"
  ],
  [
    "http://en.wikipedia.org/wiki/Jenson_Button"
  ],
  [
    "http://en.wikipedia.org/wiki/Rubens_Barrichello"
  ],
  [
    "http://en.wikipedia.org/wiki/Ralf_Schumacher"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT DISTINCT T2.forename, T2.surname, T2.url FROM lapTimes AS T1 INNER JOIN drivers AS T2 ON T2.driverId = T1.driverId WHERE T1.raceId = 161 AND T1.time LIKE '1:27%'
```

真实执行共 **9** 行，以下为前 5 行以内的样例。

```json
[
  [
    "David",
    "Coulthard",
    "http://en.wikipedia.org/wiki/David_Coulthard"
  ],
  [
    "Jarno",
    "Trulli",
    "http://en.wikipedia.org/wiki/Jarno_Trulli"
  ],
  [
    "Jenson",
    "Button",
    "http://en.wikipedia.org/wiki/Jenson_Button"
  ],
  [
    "Rubens",
    "Barrichello",
    "http://en.wikipedia.org/wiki/Rubens_Barrichello"
  ],
  [
    "Ralf",
    "Schumacher",
    "http://en.wikipedia.org/wiki/Ralf_Schumacher"
  ]
]
```

**差异行集合对比（仅预测有 9 行，仅参考有 9 行）**

仅原查询出现的行（样例）

```json
[
  [
    "http://en.wikipedia.org/wiki/David_Coulthard"
  ],
  [
    "http://en.wikipedia.org/wiki/Heinz-Harald_Frentzen"
  ],
  [
    "http://en.wikipedia.org/wiki/Jarno_Trulli"
  ],
  [
    "http://en.wikipedia.org/wiki/Jenson_Button"
  ],
  [
    "http://en.wikipedia.org/wiki/Michael_Schumacher"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "David",
    "Coulthard",
    "http://en.wikipedia.org/wiki/David_Coulthard"
  ],
  [
    "Heinz-Harald",
    "Frentzen",
    "http://en.wikipedia.org/wiki/Heinz-Harald_Frentzen"
  ],
  [
    "Jarno",
    "Trulli",
    "http://en.wikipedia.org/wiki/Jarno_Trulli"
  ],
  [
    "Jenson",
    "Button",
    "http://en.wikipedia.org/wiki/Jenson_Button"
  ],
  [
    "Michael",
    "Schumacher",
    "http://en.wikipedia.org/wiki/Michael_Schumacher"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　保留赛事和圈速筛选，同时投影名、姓和 URL 三列。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT DISTINCT d.forename,d.surname,d.url FROM drivers d JOIN lapTimes l USING (driverId) WHERE l.raceId=161 AND l.time LIKE '1:27%'
```

真实执行共 **9** 行，以下为前 5 行以内的样例。

```json
[
  [
    "David",
    "Coulthard",
    "http://en.wikipedia.org/wiki/David_Coulthard"
  ],
  [
    "Jarno",
    "Trulli",
    "http://en.wikipedia.org/wiki/Jarno_Trulli"
  ],
  [
    "Jenson",
    "Button",
    "http://en.wikipedia.org/wiki/Jenson_Button"
  ],
  [
    "Rubens",
    "Barrichello",
    "http://en.wikipedia.org/wiki/Rubens_Barrichello"
  ],
  [
    "Ralf",
    "Schumacher",
    "http://en.wikipedia.org/wiki/Ralf_Schumacher"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
