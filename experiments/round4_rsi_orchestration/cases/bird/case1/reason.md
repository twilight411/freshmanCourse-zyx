# BIRD case1 · D24-0001

**第 1 题** · **california_schools · 加州学校教育数据** · **moderate** · **incorrect** · **主因 Schema Linking**

[查看 california_schools E-R 图](../../erd/bird-california_schools.svg)

**Please list the lowest three eligible free rates for students aged 5-17 in continuation schools.**

**中文题干**　请列出继续教育学校中 5-17 岁学生最低的三个符合免费餐资格的比例。

**题目究竟想问啥**　查询继续教育学校（Continuation School）中 5-17 岁学生符合免费餐资格比例最低的 3 个比例值。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　行数不同（预测 0 行，参考 3 行）（仅预测 0 行，仅参考 3 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `eligible_free_rate`（0 行 / 去重 0 行 / 含 NULL=否 / 31 ms），参考列 `` `Free Meal Count (Ages 5-17)` / `Enrollment (Ages 5-17)` ``（3 行 / 去重 3 行 / 含 NULL=否 / 0 ms）。

原 SQL 将“继续教育学校”错误映射到 frpm.`School Type` 列，但实库中 'Continuation School' 实际存放在同表的 `Educational Option Type` 列。该列映射错误导致 WHERE 过滤无任何匹配，返回 0 行（参考为 3 行）。

**原审阅页事后复核结论（模型错误 · 筛选字段）**

Continuation School 是 Educational Option Type 的取值，不是 School Type。

### 实库数据验证证据

- 原审阅页证据。实库验证：'Continuation School' 不在 frpm.school type 中，而存在于同表的 ['Educational Option Type'] 列（实证 Schema Linking 选错筛选列）。
- 修订查询返回 3 行 / 去重 3 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 筛选字段不同（模型用 ['school type'] / 参考用 ['educational option type']）
- 排序或截断（ORDER BY / LIMIT）不同（预测 LIMIT=3 vs 参考 LIMIT=3）
- WHERE/HAVING 数值阈值不同（模型 ['0'] vs 参考 []）
- 筛选比较运算符不同（预测 ['EQ', 'GT', 'IS_NULL'] vs 参考 ['EQ', 'IS_NULL']）

### AST 子句级差异清单

- `WHERE 列：模型独有 ['school type']；参考独有 ['educational option type']`
- `ORDER/LIMIT：预测 LIMIT=3 vs 参考 LIMIT=3`
- `WHERE 数值：模型 ['0'] vs 参考 []`
- `WHERE 运算符：预测 ['EQ', 'GT', 'IS_NULL'] vs 参考 ['EQ', 'IS_NULL']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT (`Free Meal Count (Ages 5-17)` * 1.0 / `Enrollment (Ages 5-17)`) AS eligible_free_rate
FROM frpm
WHERE `School Type` = 'Continuation School'
  AND `Enrollment (Ages 5-17)` > 0
  AND `Free Meal Count (Ages 5-17)` IS NOT NULL
ORDER BY eligible_free_rate ASC
LIMIT 3;
```

真实执行共 **0** 行，以下为前 5 行以内的样例。

```json
[]
```

### 参考答案 SQL（Gold）

```sql
SELECT `Free Meal Count (Ages 5-17)` / `Enrollment (Ages 5-17)` FROM frpm WHERE `Educational Option Type` = 'Continuation School' AND `Free Meal Count (Ages 5-17)` / `Enrollment (Ages 5-17)` IS NOT NULL ORDER BY `Free Meal Count (Ages 5-17)` / `Enrollment (Ages 5-17)` ASC LIMIT 3
```

真实执行共 **3** 行，以下为前 5 行以内的样例。

```json
[
  [
    0.043478260869565216
  ],
  [
    0.07042253521126761
  ],
  [
    0.11363636363636363
  ]
]
```

**差异行集合对比（仅预测有 0 行，仅参考有 3 行）**

仅原查询出现的行（样例）

```json
[]
```

仅参考答案出现的行（样例）

```json
[
  [
    0.043478260869565216
  ],
  [
    0.07042253521126761
  ],
  [
    0.11363636363636363
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　用 Educational Option Type 筛选继续教育学校。沿用审阅页人工 SQL 的 SQLite 整型比例口径，并排除无效分母。

**修订来源**　审阅页保留的人工 SQL。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT `Free Meal Count (Ages 5-17)` / `Enrollment (Ages 5-17)` AS rate
FROM frpm
WHERE `Educational Option Type` = 'Continuation School'
  AND `Enrollment (Ages 5-17)` > 0
  AND `Free Meal Count (Ages 5-17)` IS NOT NULL
ORDER BY rate LIMIT 3
```

真实执行共 **3** 行，以下为前 5 行以内的样例。

```json
[
  [
    0.043478260869565216
  ],
  [
    0.07042253521126761
  ],
  [
    0.11363636363636363
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
