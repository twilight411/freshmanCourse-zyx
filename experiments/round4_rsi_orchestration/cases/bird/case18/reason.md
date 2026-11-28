# BIRD case18 · D24-0392

**第 392 题** · **card_games · 集换式卡牌** · **simple** · **incorrect** · **主因 Analytical & Structural**

[查看 card_games E-R 图](../../erd/bird-card_games.svg)

**Pick 3 cards with rarity of uncommon, list down name these cards according to ascending order of it's ruling date.**

**中文题干**　挑选 3 张 rarity 为 uncommon 的 cards，按其 ruling 日期的升序列出这些 cards 的 name。

**题目究竟想问啥**　按规则裁定日期（rulings.date）升序，选出 3 张稀有度为 uncommon 的不重复卡牌名称。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`

**执行现象**　行数同为 3，去重后不同（预测 1 行，参考 3 行）（仅预测 0 行，仅参考 2 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `name`（3 行 / 去重 1 行 / 含 NULL=否 / 1406 ms），参考列 `name`（3 行 / 去重 3 行 / 含 NULL=否 / 297 ms）。

原 SQL 在 `cards` 与 `rulings` 一对多连接后未对 `T1.name` 使用 `DISTINCT` 去重，导致 `LIMIT 3` 截断出的 3 行全部是同一张卡牌 `'Guerrilla Tactics'`（唯一卡名数 1 vs 参考 3）。

**事后复核结论**　固定重跑修订在一对多连接后先对卡名去重，再按裁定日期升序截取前 3 个卡名（基线、修订与参考均返回 3 行，但基线均为重复卡名）。

### 实库数据验证证据

- 修订查询返回 3 行 / 去重 3 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- DISTINCT 去重逻辑不一致（模型漏去重）

### AST 子句级差异清单

- `DISTINCT：预测=False vs 参考=True`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT T1.name
FROM cards AS T1
JOIN rulings AS T2 ON T1.uuid = T2.uuid
WHERE T1.rarity = 'uncommon'
ORDER BY T2.date ASC
LIMIT 3;
```

真实执行共 **3** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Guerrilla Tactics"
  ],
  [
    "Guerrilla Tactics"
  ],
  [
    "Guerrilla Tactics"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT DISTINCT T1.name FROM cards AS T1 INNER JOIN rulings AS T2 ON T1.uuid = T2.uuid WHERE T1.rarity = 'uncommon' ORDER BY T2.date ASC LIMIT 3
```

真实执行共 **3** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Guerrilla Tactics"
  ],
  [
    "Aura of Silence"
  ],
  [
    "Orcish Artillery"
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
    "Aura of Silence"
  ],
  [
    "Orcish Artillery"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　裁定表同一卡可有多条记录。先消除重复卡名，再对裁定日期排序并截取前三个卡名。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT DISTINCT c.name AS card_name FROM rulings r JOIN cards c USING (uuid) WHERE c.rarity='uncommon' ORDER BY r.date ASC LIMIT 3
```

真实执行共 **3** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Guerrilla Tactics"
  ],
  [
    "Aura of Silence"
  ],
  [
    "Orcish Artillery"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
