# BIRD case20 · D24-0430

**第 430 题** · **card_games · 集换式卡牌** · **simple** · **incorrect** · **主因 Schema Linking**

[查看 card_games E-R 图](../../erd/bird-card_games.svg)

**Please list top two sets of cards with their IDs that have Italian-language cards and are located in the Shadowmoor block in alphabetical order.**

**中文题干**　请按字母顺序列出包含意大利语卡牌且位于 Shadowmoor 系列块中的前两个套牌及其 ID。

**题目究竟想问啥**　按字母顺序列出位于 Shadowmoor 系列块且包含意大利语卡牌的前 2 个套牌的名称及其 ID。

未检测到高风险语义歧义模式。

**排序口径**　英文题干要求按字母顺序，数据集参考 SQL 使用 ORDER BY id。下文 EX 依照 SQLite 结果集口径，按名称排序也已单独核对。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　输出列数不同（预测 1 列，参考 2 列）（仅预测 2 行，仅参考 2 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `id`（2 行 / 去重 2 行 / 含 NULL=否 / 3515 ms），参考列 `name`、`id`（2 行 / 去重 2 行 / 含 NULL=否 / 0 ms）。

原 SQL 仅输出了 s.id 一列（返回 [[101], [485]]），遗漏了题干要求的套牌名称 sets.name；同时绕道关联 cards 与 foreign_data 并额外使用 GROUP BY id 和 MIN 聚合，未直接通过套牌翻译表 set_translations 限定语言。

**事后复核结论**　使用 set_translations 核对语言，输出名称与编号。按名称排序与按参考 ID 排序在本次两条结果上的顺序也一致。

### 实库数据验证证据

- 修订查询返回 2 行 / 去重 2 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 按名称排序得到 `[["Eventide", 101], ["Shadowmoor", 485]]`，参考顺序为 `[["Eventide", 101], ["Shadowmoor", 485]]`。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['set_translations']，多选 ['cards', 'foreign_data']
- JOIN 连接键或连接路径与参考不一致
- SELECT 输出列数不同（预测 1 列 vs 参考 2 列）
- 聚合目标列不同（预测 ['name'] vs 参考 []）
- GROUP BY 分组粒度不同（预测 ['id'] vs 参考 无分组）
- 聚合函数不同（预测 ['MIN'] vs 参考 无）
- 排序或截断（ORDER BY / LIMIT）不同（预测 LIMIT=2 vs 参考 LIMIT=2）
- 输出列范围歧义：核心答案值已包含，但返回列数与参考 SQL 不一致

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['set_translations']，多选 ['cards', 'foreign_data']`
- `JOIN ON：预测 [(('cards', 'setcode'), ('sets', 'code')), (('cards', 'uuid'), ('foreign_data', 'uuid'))] vs 参考 [(('set_translations', 'setcode'), ('sets', 'code'))]`
- `SELECT 列数：预测 1 vs 参考 2`
- `GROUP BY：预测 ['id'] vs 参考 []`
- `聚合函数：预测 ['MIN'] vs 参考 []`
- `ORDER/LIMIT：预测 LIMIT=2 vs 参考 LIMIT=2`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT s.id
FROM sets AS s
JOIN cards AS c ON c.setCode = s.code
JOIN foreign_data AS f ON f.uuid = c.uuid
WHERE s.block = 'Shadowmoor'
  AND f.language = 'Italian'
GROUP BY s.id
ORDER BY MIN(s.name) ASC
LIMIT 2;
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    101
  ],
  [
    485
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT T1.name, T1.id FROM sets AS T1 INNER JOIN set_translations AS T2 ON T1.code = T2.setCode WHERE T1.block = 'Shadowmoor' AND T2.language = 'Italian' ORDER BY T1.id LIMIT 2
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Eventide",
    101
  ],
  [
    "Shadowmoor",
    485
  ]
]
```

**差异行集合对比（仅预测有 2 行，仅参考有 2 行）**

仅原查询出现的行（样例）

```json
[
  [
    101
  ],
  [
    485
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "Eventide",
    101
  ],
  [
    "Shadowmoor",
    485
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　语言绑定在 set_translations，按套牌编号排序，输出名称与编号。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT s.name, s.id FROM set_translations t JOIN sets s ON t.setCode=s.code WHERE t.language='Italian' AND s.block='Shadowmoor' ORDER BY s.id ASC LIMIT 2
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Eventide",
    101
  ],
  [
    "Shadowmoor",
    485
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
