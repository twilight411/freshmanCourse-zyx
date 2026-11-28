# BIRD case1 · D24-0009

**跨表字段与存储值重绑**

数学成绩使用 satscores，资助类型改绑到 frpm 的 Charter Funding Type，并用学校代码连接。原查询在 schools 上找 FundingType，不能表达这道题的资助字段。

题目原文

> Among the schools with the average score in Math over 560 in the SAT test, how many schools are directly charter-funded?

数据源为 `california_schools`。BIRD Dev 2024 + 第 4 轮 N3 关/开历史轨迹的 N4 候选，复用相同题号既有人工规则。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。 本次原 SQL 样本 `[[0]]`，修订后样本 `[[2]]`。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
