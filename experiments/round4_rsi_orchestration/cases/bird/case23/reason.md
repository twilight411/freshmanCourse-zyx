# BIRD case23 · D24-0653

**从用户表查展示名**

先取浏览量最高帖子记录的 OwnerUserId，再以用户主键取 DisplayName。

## 原题与错误来源

> What is the owner's display name of the most popular post?

审阅页轮次 full_sqlite_deepseek，原题编号 #653，数据库 codebase_community。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。直接查询了 `posts.OwnerDisplayName` 而未通过 `posts.OwnerUserId = users.Id` 关联 `users` 表取 `DisplayName`，因正常用户的 `OwnerDisplayName` 为 NULL，导致预测返回 `[[None]]`（Gold 返回 `[['Sharpie']]`）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
