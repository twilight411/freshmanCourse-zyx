# BIRD case22 · D24-0500

**第 500 题** · **card_games · 集换式卡牌** · **moderate** · **incorrect** · **主因 Predicate & Filtering**

[查看 card_games E-R 图](../../erd/bird-card_games.svg)

**Tell the Japanese name of the set which card "Fellwar Stone" is in it.**

**中文题干**　列出包含卡牌 "Fellwar Stone" 的套牌名称的日文名。

**题目究竟想问啥**　查询包含卡牌 "Fellwar Stone" 的所有系列对应的非空日语译名。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数不同（预测 6 行，参考 5 行）（仅预测 1 行，仅参考 0 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `translation`（6 行 / 去重 6 行 / 含 NULL=是 / 94 ms），参考列 `translation`（5 行 / 去重 5 行 / 含 NULL=否 / 125 ms）。

原 SQL 虽通过 DISTINCT 命中了全部 5 个有效日语译名，但缺少 st.translation IS NOT NULL 条件，导致结果中额外保留了 1 行 NULL（预测 6 行 vs 参考 5 行）。

**事后复核结论**　固定重跑修订在保留原连接与日语筛选的前提下，补充排除 translation 为空的条件，重跑后收敛为 5 行并与参考一致。

### 实库数据验证证据

- 修订查询返回 5 行 / 去重 5 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 筛选字段不同（模型用 无 / 参考用 ['translation']）
- DISTINCT 去重逻辑不一致（模型多加去重）
- NULL 值过滤条件不同（IS NOT NULL / IS NULL）
- 筛选比较运算符不同（预测 ['EQ'] vs 参考 ['EQ', 'IS_NULL']）
- 逻辑连接（AND/OR/NOT）或 HAVING 条件不同

### AST 子句级差异清单

- `WHERE 列：模型独有 []；参考独有 ['translation']`
- `DISTINCT：预测=True vs 参考=False`
- `NULL 过滤：预测=False vs 参考=True`
- `WHERE 运算符：预测 ['EQ'] vs 参考 ['EQ', 'IS_NULL']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT DISTINCT st.translation
FROM cards AS c
JOIN set_translations AS st ON c.setCode = st.setCode
WHERE c.name = 'Fellwar Stone'
  AND st.language = 'Japanese';
```

真实执行共 **6** 行，以下为前 5 行以内的样例。

```json
[
  [
    null
  ],
  [
    "第９版 基本セット"
  ],
  [
    "Commander (2015 Edition)"
  ],
  [
    "Commander (2016 Edition)"
  ],
  [
    "Commander (2017 EDITION)"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT T2.translation FROM cards AS T1 INNER JOIN set_translations AS T2 ON T2.setCode = T1.setCode WHERE T1.name = 'Fellwar Stone' AND T2.language = 'Japanese' AND T2.translation IS NOT NULL
```

真实执行共 **5** 行，以下为前 5 行以内的样例。

```json
[
  [
    "第９版 基本セット"
  ],
  [
    "Commander (2015 Edition)"
  ],
  [
    "Commander (2016 Edition)"
  ],
  [
    "Commander (2017 EDITION)"
  ],
  [
    "Magic: the Gathering Commander"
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

**调整做法**　保留 Fellwar Stone 的套牌翻译连接与日语条件，同时排除 translation 为空。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT DISTINCT t.translation FROM set_translations t JOIN cards c USING (setCode) WHERE t.language='Japanese' AND c.name='Fellwar Stone' AND t.translation IS NOT NULL
```

真实执行共 **5** 行，以下为前 5 行以内的样例。

```json
[
  [
    "第９版 基本セット"
  ],
  [
    "Commander (2015 Edition)"
  ],
  [
    "Commander (2016 Edition)"
  ],
  [
    "Commander (2017 EDITION)"
  ],
  [
    "Magic: the Gathering Commander"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
