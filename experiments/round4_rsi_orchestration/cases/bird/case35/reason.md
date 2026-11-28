# BIRD case35 · D24-1314

**第 1314 题** · **student_club · 学生社团活动与财务** · **simple** · **incorrect** · **主因 Predicate & Filtering**

[查看 student_club E-R 图](../../erd/bird-student_club.svg)

**Please list the full names of the students in the Student_Club that come from the Art and Design Department.**

**中文题干**　请列出 Student_Club 中来自艺术与设计系学生的全名。

**题目究竟想问啥**　列出 Student_Club 中来自艺术与设计系（Art and Design Department）学生的名和姓（first_name, last_name）。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数不同（预测 0 行，参考 1 行）（仅预测 0 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `first_name`、`last_name`（0 行 / 去重 0 行 / 含 NULL=否 / 16 ms），参考列 `first_name`、`last_name`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 将 `major.department` 的过滤值写为 `'Art and Design'`，漏掉了实库取值中的 `' Department'` 后缀。实库验证与归档人工备注均表明该列不存在 `'Art and Design'`，导致过滤返回 0 行（参考为 1 行 `['Amy', 'Firth']`）。

**原审阅页事后复核结论（模型错误 · 枚举值）**

部门名称在库中是 Art and Design Department，模型少了 Department。

### 实库数据验证证据

- 原审阅页证据。实库验证：major.department 中完全不存在取值 'Art and Design'，直接导致预测返回 0 行。
- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- WHERE 文本筛选值不同（模型 ['Art and Design'] vs 参考 ['Art and Design Department']）

### AST 子句级差异清单

- `WHERE 文本值：模型 ['Art and Design'] vs 参考 ['Art and Design Department']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT member.first_name, member.last_name
FROM member
JOIN major ON member.link_to_major = major.major_id
WHERE major.department = 'Art and Design';
```

真实执行共 **0** 行，以下为前 5 行以内的样例。

```json
[]
```

### 参考答案 SQL（Gold）

```sql
SELECT T1.first_name, T1.last_name FROM member AS T1 INNER JOIN major AS T2 ON T1.link_to_major = T2.major_id WHERE T2.department = 'Art and Design Department'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Amy",
    "Firth"
  ]
]
```

**差异行集合对比（仅预测有 0 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[]
```

仅参考答案出现的行（样例）

```json
[
  [
    "Amy",
    "Firth"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　实库部门值包括 Department 后缀。保留成员与专业表的关系，再返回姓名。

**修订来源**　审阅页保留的人工 SQL。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT m.first_name, m.last_name FROM member AS m
JOIN major AS j ON m.link_to_major = j.major_id
WHERE j.department = 'Art and Design Department'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Amy",
    "Firth"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
