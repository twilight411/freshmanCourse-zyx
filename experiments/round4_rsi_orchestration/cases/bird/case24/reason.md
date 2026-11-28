# BIRD case24 · D24-0698

**第 698 题** · **codebase_community · 程序员问答社区** · **simple** · **incorrect** · **主因 Analytical & Structural**

[查看 codebase_community E-R 图](../../erd/bird-codebase_community.svg)

**How many comments and answers were left by the users on the post with the title 'Clustering 1D data'?**

**中文题干**　在标题为 'Clustering 1D data' 的帖子上，用户留下了多少条评论和回答？

**题目究竟想问啥**　查询标题为 'Clustering 1D data' 的帖子所拥有的评论数和回答数。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`

**执行现象**　输出列数不同（预测 1 列，参考 2 列）（仅预测 2 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(*)`（2 行 / 去重 2 行 / 含 NULL=否 / 890 ms），参考列 `CommentCount`、`AnswerCount`（1 行 / 去重 1 行 / 含 NULL=否 / 172 ms）。

原 SQL 未直接读取 posts 表的计数字段，而是关联 comments 与子帖分别 COUNT 并用 UNION ALL 纵向拼接，输出 2 行 1 列（[[6], [4]]）。虽然数值正确，但结果集形状与参考要求的单行两列（[[6, 4]]）不符。

**事后复核结论**　固定重跑修订改为直接从目标帖子记录取出 CommentCount 与 AnswerCount 两列，避免用 UNION ALL 纵向堆叠两个指标，重跑后返回 1 行 2 列并与参考一致。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 无，多选 ['comments']
- SELECT 输出列数不同（预测 1 列 vs 参考 2 列）
- WHERE 筛选字段不同（模型用 ['id', 'parentid', 'postid'] / 参考用 无）
- 聚合函数不同（预测 ['COUNT'] vs 参考 无）
- 集合运算（UNION/INTERSECT/EXCEPT）结构不同
- WHERE 文本筛选值不同（模型 ['Clustering 1D data', 'Clustering 1D data', 'Clustering 1D data'] vs 参考 ['Clustering 1D data']）
- WHERE/HAVING 数值阈值不同（模型 ['2'] vs 参考 []）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 无，多选 ['comments']`
- `SELECT 列数：预测 1 vs 参考 2`
- `WHERE 列：模型独有 ['id', 'parentid', 'postid', 'posttypeid']；参考独有 []`
- `聚合函数：预测 ['COUNT'] vs 参考 []`
- `WHERE 文本值：模型 ['Clustering 1D data', 'Clustering 1D data', 'Clustering 1D data'] vs 参考 ['Clustering 1D data']`
- `WHERE 数值：模型 ['2'] vs 参考 []`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(*)
FROM comments
WHERE PostId = (SELECT Id FROM posts WHERE Title = 'Clustering 1D data')
UNION ALL
SELECT COUNT(*)
FROM posts
WHERE ParentId = (SELECT Id FROM posts WHERE Title = 'Clustering 1D data')
  AND PostTypeId = 2;
```

真实执行共 **2** 行，以下为前 5 行以内的样例。

```json
[
  [
    6
  ],
  [
    4
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT CommentCount, AnswerCount FROM posts WHERE Title = 'Clustering 1D data'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    6,
    4
  ]
]
```

**差异行集合对比（仅预测有 2 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    4
  ],
  [
    6
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    6,
    4
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　两个统计字段都可从目标帖子直接取出，避免把两个数字用 UNION ALL 纵向堆叠。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT p.CommentCount AS comments,p.AnswerCount AS answers FROM posts p WHERE p.Title='Clustering 1D data'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    6,
    4
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
