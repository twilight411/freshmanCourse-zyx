# BIRD case21 · D24-0431

**第 431 题** · **card_games · 集换式卡牌** · **challenging** · **incorrect** · **主因 Predicate & Filtering**

[查看 card_games E-R 图](../../erd/bird-card_games.svg)

**Which set is not available outside of the United States and has foil cards with Japanese writing on them? Please include the set ID in your response.**

**中文题干**　哪一套牌仅在美国以外不可用，且拥有带有日文书写的闪卡？请在回答中包含套牌 ID。

**题目究竟想问啥**　查询仅在美国本土可用（isForeignOnly = 0）、仅含闪卡（isFoilOnly = 1）且包含日语文本的套牌名称与套牌 ID。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`、`Schema Linking`

**执行现象**　输出列数不同（预测 1 列，参考 2 列）（仅预测 0 行，仅参考 10 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `id`（0 行 / 去重 0 行 / 含 NULL=否 / 421 ms），参考列 `name`、`id`（10 行 / 去重 10 行 / 含 NULL=否 / 0 ms）。

原 SQL 将“not available outside of the United States”的布尔方向写反，误设为 s.isForeignOnly = 1（应为 0），同时关联了 cards 与 foreign_data 而未用 set_translations 且漏选套牌名称列，最终返回 0 行（参考为 10 行 2 列）。

**事后复核结论**　固定重跑修订将条件修正为 isForeignOnly = 0，改用 sets 连接 set_translations 限定日语，并补全套牌名称与编号两列输出，重跑后返回 10 行并与参考一致。

### 实库数据验证证据

- 修订查询返回 10 行 / 去重 10 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['set_translations']，多选 ['cards', 'foreign_data']
- JOIN 连接键或连接路径与参考不一致
- SELECT 输出列数不同（预测 1 列 vs 参考 2 列）
- DISTINCT 去重逻辑不一致（模型多加去重）
- WHERE/HAVING 数值阈值不同（模型 ['1', '1'] vs 参考 ['0', '1']）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['set_translations']，多选 ['cards', 'foreign_data']`
- `JOIN ON：预测 [(('cards', 'setcode'), ('sets', 'code')), (('cards', 'uuid'), ('foreign_data', 'uuid'))] vs 参考 [(('set_translations', 'setcode'), ('sets', 'code'))]`
- `SELECT 列数：预测 1 vs 参考 2`
- `DISTINCT：预测=True vs 参考=False`
- `WHERE 数值：模型 ['1', '1'] vs 参考 ['0', '1']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT DISTINCT s.id
FROM sets AS s
JOIN cards AS c ON c.setCode = s.code
JOIN foreign_data AS f ON f.uuid = c.uuid
WHERE s.isForeignOnly = 1
  AND s.isFoilOnly = 1
  AND f.language = 'Japanese';
```

真实执行共 **0** 行，以下为前 5 行以内的样例。

```json
[]
```

### 参考答案 SQL（Gold）

```sql
SELECT T1.name, T1.id FROM sets AS T1 INNER JOIN set_translations AS T2 ON T1.code = T2.setCode WHERE T2.language = 'Japanese' AND T1.isFoilOnly = 1 AND T1.isForeignOnly = 0
```

真实执行共 **10** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Commander's Arsenal",
    50
  ],
  [
    "Premium Deck Series: Fire and Lightning",
    307
  ],
  [
    "From the Vault: Exiled",
    522
  ],
  [
    "From the Vault: Relics",
    523
  ],
  [
    "From the Vault: Legends",
    524
  ]
]
```

**差异行集合对比（仅预测有 0 行，仅参考有 10 行）**

仅原查询出现的行（样例）

```json
[]
```

仅参考答案出现的行（样例）

```json
[
  [
    "Commander's Arsenal",
    50
  ],
  [
    "From the Vault: Angels",
    528
  ],
  [
    "From the Vault: Annihilation",
    527
  ],
  [
    "From the Vault: Exiled",
    522
  ],
  [
    "From the Vault: Legends",
    524
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　使用 isForeignOnly=0，用套牌翻译限定日语，返回套牌名和编号。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT s.name,s.id FROM set_translations t JOIN sets s ON t.setCode=s.code WHERE s.isFoilOnly=1 AND s.isForeignOnly=0 AND t.language='Japanese'
```

真实执行共 **10** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Commander's Arsenal",
    50
  ],
  [
    "Premium Deck Series: Fire and Lightning",
    307
  ],
  [
    "From the Vault: Exiled",
    522
  ],
  [
    "From the Vault: Relics",
    523
  ],
  [
    "From the Vault: Legends",
    524
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
