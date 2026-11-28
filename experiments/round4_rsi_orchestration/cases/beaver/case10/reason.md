# BEAVER case10 · nova_240

**空 JSON 数组的文本表示有两个字符**

INSTANCE_EXTRA.PCI_REQUESTS 中 7171 条是 `[]`，77 条是 SQL NULL，只有 5 条是其他值。把 `[]` 视为非空文本会明显扩大样本。 原查询用了 NULLIF(TRIM(pci_requests),'')，误纳空 JSON 数组，得到 8 个状态。修订明确排掉 `[]`。然后对各 VM state 的均值再做无权平均。

题目原文

> For each VM state, show the VM state, the average/range/variance of instance memory (in MB) for instances that have a non-empty PCI requests value recorded in the instance extra table, along with the overall average of the per-VM-state average memory across all VM states. Do not return any rounded answers.

数据源为 `nova`。BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。

## 本次执行证据

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 8 | 8 | 5 | 0 |
| 调整后 SQL | 1 | 1 | 5 | 1 |
| 数据集参考 SQL | 1 | 1 | 5 | 参考 |

调整后与参考的输出列数和完整结果集一致。原 SQL 返回 8 行，参考返回 1 行。

[前端编排](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
