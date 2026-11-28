# BIRD case23 · D24-0653

**第 653 题** · **codebase_community · 程序员问答社区** · **simple** · **incorrect** · **主因 Schema Linking**

[查看 codebase_community E-R 图](../../erd/bird-codebase_community.svg)

**What is the owner's display name of the most popular post?**

**中文题干**　最受欢迎帖子的所有者显示名称是什么？

**题目究竟想问啥**　查询浏览量最高（最受欢迎）的帖子的所有者显示名称。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `OwnerDisplayName`（1 行 / 去重 1 行 / 含 NULL=是 / 360 ms），参考列 `DisplayName`（1 行 / 去重 1 行 / 含 NULL=否 / 172 ms）。

原 SQL 仅按列名相似直接读取 posts.OwnerDisplayName，未通过 posts.OwnerUserId = users.Id 关联 users 表获取 DisplayName。由于正常用户的 posts.OwnerDisplayName 为 NULL，预测返回 [[None]]，未能得到参考结果 [['Sharpie']]。

**事后复核结论**　固定重跑修订改为先取浏览量最高帖子的 OwnerUserId，再按用户主键从 users 表读取 DisplayName，重跑结果与参考一致（1 行）。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['users']，多选 无
- SELECT 输出字段不同（模型多 ['ownerdisplayname'] / 漏 ['displayname']）
- WHERE 筛选字段不同（模型用 无 / 参考用 ['id', 'owneruserid', 'viewcount']）
- 排序或截断（ORDER BY / LIMIT）不同（预测 LIMIT=1 vs 参考 LIMIT=None）
- WHERE/HAVING 数值阈值不同（模型 [] vs 参考 ['1']）
- 筛选比较运算符不同（预测 [] vs 参考 ['EQ']）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['users']，多选 无`
- `SELECT 列：模型独有 ['ownerdisplayname']；参考独有 ['displayname']`
- `WHERE 列：模型独有 []；参考独有 ['id', 'owneruserid', 'viewcount']`
- `ORDER/LIMIT：预测 LIMIT=1 vs 参考 LIMIT=None`
- `WHERE 数值：模型 [] vs 参考 ['1']`
- `WHERE 运算符：预测 [] vs 参考 ['EQ']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT OwnerDisplayName
FROM posts
ORDER BY ViewCount DESC
LIMIT 1;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    null
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT DisplayName FROM users WHERE Id = ( SELECT OwnerUserId FROM posts ORDER BY ViewCount DESC LIMIT 1 )
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Sharpie"
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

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
[
  [
    "Sharpie"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　先取浏览量最高帖子记录的 OwnerUserId，再以用户主键取 DisplayName。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT u.DisplayName FROM (SELECT OwnerUserId FROM posts ORDER BY ViewCount DESC LIMIT 1) p JOIN users u ON u.Id=p.OwnerUserId
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "Sharpie"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
