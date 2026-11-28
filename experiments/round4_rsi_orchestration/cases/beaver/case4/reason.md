# BEAVER case4 · dw_19

**超过 9 学分是部门资格，均值使用完整课程群**

用 HAVING MAX(total_units)>9 筛部门。若把条件放入 WHERE total_units>9，均值、极差和方差的输入同时被改写。 初答把课程快照映射到按学期关联的 SUBJECT_SUMMARY，结果有 25 组。修订对齐标注的三张目录表和 COURSE/SUBJECT_CODE 关系，并保留组内完整学分。

题目原文

> For each department, list the department name, the average, range, and variance of the total units for subjects offered in the 2022 academic year that are degree granting and have at least one subject with more than 9 total units, but only include departments that are not 'Mathematics' (Course 18). Do not return any rounded answers.

数据源为 `dw`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 25 | 25 | 4 | 0 |
| 调整后 SQL | 24 | 24 | 4 | 1 |
| 数据集参考 SQL | 24 | 24 | 4 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 返回 25 行，参考返回 24 行。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
