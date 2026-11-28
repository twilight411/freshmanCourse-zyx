# BIRD case35 · D24-1314

**专业部门使用完整枚举名**

实库部门值包括 Department 后缀。保留成员与专业表的关系，再返回姓名。

## 原题与错误来源

> Please list the full names of the students in the Student_Club that come from the Art and Design Department.

审阅页轮次 full_sqlite_deepseek，原题编号 #1314，数据库 student_club。错题的题意歧义列表为空。

审阅页归类为 Predicate & Filtering。WHERE 条件将 major.department 过滤值写为 'Art and Design'，漏掉了实库中的 ' Department' 后缀（正确值为 'Art and Design Department'），导致预测返回 0 行（Gold 为 1 行 ['Amy', 'Firth']）。

修订来源为审阅页保留的人工 SQL。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 0 | 0 | 2 | 0 |
| 修订 SQL | 1 | 1 | 2 | 1 |
| 参考 SQL | 1 | 1 | 2 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 0 行，参考返回 1 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
