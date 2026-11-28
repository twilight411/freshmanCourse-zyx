# BIRD case3 · D24-0199

**按分子去重计数**

atom 与 molecule 是多对一关系。把匹配钠的原子行映射到负类分子，再按 molecule_id 去重，避免多颗原子重复计数。

题目原文

> In the molecule containing sodium atoms, how many are non-carcinogenic?

数据源为 `toxicology`。BIRD Dev 2024 + 第 4 轮 N3 关/开历史轨迹的 N4 候选，复用相同题号既有人工规则。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 调整后 SQL | 1 | 1 | 1 | 1 |
| 数据集参考 SQL | 1 | 1 | 1 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 的行数和列数也相同，但返回值不同。 本次原 SQL 样本 `[[17]]`，修订后样本 `[[11]]`。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
