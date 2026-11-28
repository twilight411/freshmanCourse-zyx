# BIRD case24 · D24-0698

**以单行两列返回评论数与回答数**

两个统计字段都可从目标帖子直接取出，避免把两个数字用 UNION ALL 纵向堆叠。

## 原题与错误来源

> How many comments and answers were left by the users on the post with the title 'Clustering 1D data'?

审阅页轮次 full_sqlite_deepseek，原题编号 #698，数据库 codebase_community。错题的题意歧义列表为空。

审阅页归类为 Analytical & Structural。使用 UNION ALL 将 comments 计数与 posts 回答计数纵向拼成 2 行 1 列（预测返回 [[6], [4]]），而参考结果要求单行两列（[[6, 4]]），导致结果集形状与输出粒度不符（实际上可直接读取 posts.CommentCount 和 posts.AnswerCount）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 2 | 2 | 1 | 0 |
| 修订 SQL | 1 | 1 | 2 | 1 |
| 参考 SQL | 1 | 1 | 2 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的输出列数与参考不同。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
