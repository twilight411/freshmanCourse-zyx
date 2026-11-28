# BIRD case2 · D24-0048

**比率共用同一总体**

分子、分母都限定为 Orange County 的 Merged 学校，分别统计目标 DOC 类型。原查询没有把合并状态一致地应用到两类学校。

题目原文

> What is the ratio of merged Unified School District schools in Orange County to merged Elementary School District schools?

数据源为 `california_schools`。BIRD Dev 2024 + 第 4 轮 N3 关/开历史轨迹的 N4 候选，复用相同题号既有人工规则。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。 本次原 SQL 样本 `[[2.3946188340807173]]`，修订后样本 `[[0.5714285714285714]]`。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
