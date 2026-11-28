# BIRD case19 · D24-0393

**第 393 题** · **card_games · 集换式卡牌** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 card_games E-R 图](../../erd/bird-card_games.svg)

**On how many cards designed by John Avon is its foil non-powerful?**

**中文题干**　由 John Avon 设计的 cards 中，有多少张的 foil 是非强力版 (non-powerful)？

**题目究竟想问啥**　统计由画师 John Avon 设计的卡牌中，非强力闪卡（即 cardKingdomId 或 cardKingdomFoilId 至少有一列为 NULL）的数量。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(*)`（1 行 / 去重 1 行 / 含 NULL=否 / 78 ms），参考列 `COUNT(id)`（1 行 / 去重 1 行 / 含 NULL=否 / 78 ms）。

原 SQL 在对“两列均非 NULL”取反时收窄了条件，误写为 cardKingdomFoilId IS NOT NULL AND cardKingdomId IS NULL，漏计了 cardKingdomFoilId 为 NULL 的卡牌，导致统计结果仅为 37（参考值为 739）。

**事后复核结论**　固定重跑修订将筛选条件改回 cardKingdomId 或 cardKingdomFoilId 任一为 NULL 的 OR 逻辑，以完整覆盖强力闪卡定义的补集，重跑后与参考结果一致（1 行）。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- SELECT 输出字段不同（模型多 无 / 漏 ['id']）
- 聚合目标列不同（预测 [] vs 参考 ['id']）
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同

### AST 子句级差异清单

- `SELECT 列：模型独有 []；参考独有 ['id']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(*)
FROM cards
WHERE artist = 'John Avon'
  AND cardKingdomFoilId IS NOT NULL
  AND cardKingdomId IS NULL;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    37
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT COUNT(id) FROM cards WHERE (cardKingdomId IS NULL OR cardKingdomFoilId IS NULL) AND artist = 'John Avon'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    739
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    37
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    739
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　非强力闪卡包括任意一个 ID 缺失的情形，使用 OR 而非固定要求其中一列非空。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT COUNT(c.id) FROM cards c WHERE c.artist='John Avon' AND (c.cardKingdomFoilId IS NULL OR c.cardKingdomId IS NULL)
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    739
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
