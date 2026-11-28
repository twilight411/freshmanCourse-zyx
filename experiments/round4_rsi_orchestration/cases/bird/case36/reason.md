# BIRD case36 · D24-1464

**第 1464 题** · **student_club · 学生社团活动与财务** · **challenging** · **incorrect** · **主因 Predicate & Filtering**

[查看 student_club E-R 图](../../erd/bird-student_club.svg)

**Write the full names of students who received funds on the date of 9/9/2019 and include the amount received.**

**中文题干**　写出在2019年9月9日收到资金的学生的全名，并包含收到的金额。

**题目究竟想问啥**　列出在 2019 年 9 月 9 日（date_received = '2019-09-09'）收到资金的成员全名（first_name, last_name）及收款金额（amount）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数不同（预测 0 行，参考 2 行）（仅预测 0 行，仅参考 2 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `first_name`、`last_name`、`amount`（0 行 / 去重 0 行 / 含 NULL=否 / 0 ms），参考列 `first_name`、`last_name`、`amount`（2 行 / 去重 2 行 / 含 NULL=否 / 0 ms）。

原 SQL 直接沿用题干日期字面量 `'9/9/2019'` 匹配 `income.date_received`，而实库存储为 ISO 格式 `'2019-09-09'`，导致过滤返回 0 行（参考为 2 行）。此外，AST 对比显示原 SQL 未按参考路径关联 `attendance` 与 `event` 表，也未对结果去重。

**事后复核结论**　固定重跑的修订将日期条件改写为 ISO 格式 `'2019-09-09'`，并按参考口径通过出席记录限定成员及对最终三列去重，输出由 0 行变为 2 行（与参考一致）。

### 实库数据验证证据

- 原审阅页证据。实库验证：income.date_received 中完全不存在取值 '9/9/2019'，直接导致预测返回 0 行。
- 修订查询返回 2 行 / 去重 2 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['attendance', 'event']，多选 无
- JOIN 连接键或连接路径与参考不一致
- DISTINCT 去重逻辑不一致（模型漏去重）
- WHERE 文本筛选值不同（模型 ['9/9/2019'] vs 参考 ['2019-09-09']）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['attendance', 'event']，多选 无`
- `JOIN ON：预测 [(('income', 'link_to_member'), ('member', 'member_id'))] vs 参考 [(('attendance', 'link_to_event'), ('event', 'event_id')), (('attendance', 'link_to_member'), ('member', 'member_id')), (('income', 'link_to_member'), ('member', 'member_id'))]`
- `DISTINCT：预测=False vs 参考=True`
- `WHERE 文本值：模型 ['9/9/2019'] vs 参考 ['2019-09-09']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT member.first_name, member.last_name, income.amount
FROM member
JOIN income ON member.member_id = income.link_to_member
WHERE income.date_received = '9/9/2019';
```

真实执行共 **0** 行，以下为前 5 行以内的样例。

```json
[]
```

### 参考答案 SQL（Gold）

```sql
SELECT DISTINCT T3.first_name, T3.last_name, T4.amount FROM event AS T1 INNER JOIN attendance AS T2 ON T1.event_id = T2.link_to_event INNER JOIN member AS T3 ON T3.member_id = T2.link_to_member INNER JOIN income AS T4 ON T4.link_to_member = T3.member_id WHERE T4.date_received = '2019-09-09'
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Sacha",
    "Harrison",
    50
  ],
  [
    "Carlo",
    "Jacobs",
    50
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
    "Carlo",
    "Jacobs",
    50
  ],
  [
    "Sacha",
    "Harrison",
    50
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　将日期写成 ISO 格式。根据出席记录限定成员并按最终三列去重。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT DISTINCT m.first_name,m.last_name,i.amount FROM member m JOIN income i ON i.link_to_member=m.member_id WHERE i.date_received='2019-09-09' AND EXISTS(SELECT 1 FROM attendance a JOIN event e ON e.event_id=a.link_to_event WHERE a.link_to_member=m.member_id)
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Sacha",
    "Harrison",
    50
  ],
  [
    "Carlo",
    "Jacobs",
    50
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
