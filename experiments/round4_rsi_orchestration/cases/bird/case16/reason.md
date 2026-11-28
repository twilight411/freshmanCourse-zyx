# BIRD case16 · D24-0357

**第 357 题** · **card_games · 集换式卡牌** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 card_games E-R 图](../../erd/bird-card_games.svg)

**What type of promotion is of card 'Duress'?**

**中文题干**　卡牌 'Duress' 属于哪种促销类型？

**题目究竟想问啥**　查询 `cards` 表中名称为 `Duress` 的卡牌的非空促销类型（`promoTypes`）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数不同（预测 29 行，参考 4 行）（仅预测 1 行，仅参考 0 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `promoTypes`（29 行 / 去重 4 行 / 含 NULL=是 / 2578 ms），参考列 `promoTypes`（4 行 / 去重 3 行 / 含 NULL=否 / 94 ms）。

原 SQL 仅限定卡名而遗漏了 `promoTypes IS NOT NULL` 过滤条件，把没有促销类型的印刷版本一并查出，返回 29 行且包含大量 `NULL`，与参考仅返回的 4 行非空值不符。

**事后复核结论**　固定重跑修订在限定卡名 `Duress` 后补充排除无促销类型的印刷版本，使结果从 29 行对齐到参考的 4 行。

### 实库数据验证证据

- 原审阅页证据。执行结果证实：模型输出包含 NULL，而参考结果已排除 NULL。
- 修订查询返回 4 行 / 去重 3 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 筛选字段不同（模型用 无 / 参考用 ['promotypes']）
- NULL 值过滤条件不同（IS NOT NULL / IS NULL）
- 筛选比较运算符不同（预测 ['EQ'] vs 参考 ['EQ', 'IS_NULL']）
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同
- 空值口径歧义：题干未提排除 NULL，但参考与模型对 NULL 处理不同

### AST 子句级差异清单

- `WHERE 列：模型独有 []；参考独有 ['promotypes']`
- `NULL 过滤：预测=False vs 参考=True`
- `WHERE 运算符：预测 ['EQ'] vs 参考 ['EQ', 'IS_NULL']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT promoTypes
FROM cards
WHERE name = 'Duress';
```

真实执行共 **29** 行，以下为前 5 行以内的样例。

```json
[
  [
    null
  ],
  [
    null
  ],
  [
    null
  ],
  [
    null
  ],
  [
    null
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT promoTypes FROM cards WHERE name = 'Duress' AND promoTypes IS NOT NULL
```

真实执行共 **4** 行，以下为前 5 行以内的样例。

```json
[
  [
    "tourney,fnm"
  ],
  [
    "arenaleague"
  ],
  [
    "mediainsert"
  ],
  [
    "mediainsert"
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 0 行）**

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
[]
```

## 修订 SQL 与复跑结果

**调整做法**　先限定卡名 Duress，再排除没有促销类型的印刷版本。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT c.promoTypes AS promotion FROM cards c WHERE c.name='Duress' AND c.promoTypes IS NOT NULL
```

真实执行共 **4** 行，以下为前 5 行以内的样例。

```json
[
  [
    "tourney,fnm"
  ],
  [
    "arenaleague"
  ],
  [
    "mediainsert"
  ],
  [
    "mediainsert"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
