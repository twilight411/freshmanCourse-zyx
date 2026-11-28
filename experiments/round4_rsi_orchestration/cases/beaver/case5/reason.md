# BEAVER case5 · dw_5181

**学年目录与学期快照的覆盖不同**

先数具有非空学分的部门代码。学年课程目录有 44 个，按学期拼 SUBJECT_SUMMARY 仅有 26 个，之后再应用学位和排除 Biology 条件。 我的快照路径得到 24 组。修订用直接存 ACADEMIC_YEAR 的开课目录，再按部门全名统计。

题目原文

> For each department, provide the department's full name and calculate the range and variance of the total units for subjects offered by that department in the academic year 2024, but only include departments that are degree-granting and exclude the Biology department (Course 7). Do not return any rounded answers.

数据源为 `dw`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 24 | 24 | 3 | 0 |
| 调整后 SQL | 35 | 35 | 3 | 1 |
| 数据集参考 SQL | 35 | 35 | 3 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 返回 24 行，参考返回 35 行。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
