# BEAVER case10 · nova_240

**第 nova_240 题** · **nova · OpenStack 计算** · **难度未标注** · **incorrect** · **主因 Predicate & Filtering**

[查看 nova E-R 图](../../erd/beaver-nova.md)

**For each VM state, show the VM state, the average/range/variance of instance memory (in MB) for instances that have a non-empty PCI requests value recorded in the instance extra table, along with the overall average of the per-VM-state average memory across all VM states. Do not return any rounded answers.**

**中文题干**　针对每种虚拟机状态，显示虚拟机状态、在实例扩展表中记录了非空 PCI 请求值的实例内存（MB）的均值、极差和方差，以及所有虚拟机状态各自平均内存的总体平均值。不要对结果四舍五入。

**题目究竟想问啥**　实体为虚拟机实例及其扩展信息表 instance_extra；筛选 PCI 请求值非空的实例，按 vm_state 聚合计算内存的均值、极差与方差，再对各状态均值求无权总平均。

本题沿用 BEAVER 逐题审计的题意和参考 SQL。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Predicate & Filtering`

**执行现象**　行数不同（预测 8 行，参考 1 行）（仅预测 8 行，仅参考 1 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `vm_state`、`a`、`r`、`v`、`AVG(a) OVER()`（8 行 / 去重 8 行 / 含 NULL=否 / 109 ms），参考列 `vm_state`、`avg_memory_mb`、`memory_mb_range`、`memory_mb_variance`、`avg_of_avg_memory_mb`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 仅用 NULLIF(TRIM(e.pci_requests),'') IS NOT NULL 判空，未能识别以字符串 '[]' 存储的空 JSON 数组（库内共 7171 条，另有 77 条 SQL NULL，仅 5 条为其他值）。这导致大量空 PCI 请求实例被误纳入，返回 8 个虚拟机状态而非参考的 1 个。

**事后复核结论**　修订版改用 e.pci_requests <> '[]' 显式排除空 JSON 数组（同时自然排除 SQL NULL），并对各状态的平均内存做无权平均，结果行数由 8 行收敛至与参考一致的 1 行。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 原本地逐题审计还做过「字符串非空和 JSON 数组有元素的差异」探针，返回 3 行。

### 细粒度错因拆解

- 未识别序列化空 JSON 数组 '[]' 的非空文本表示
- 仅依赖 TRIM 与 NULLIF 判空导致误纳 7171 条无效记录

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- SELECT 输出｜预测 `vm_state`、`a`、`r`、`v`、`AVG(a) OVER ()` · 参考 `inner_cte.vm_state`、`inner_cte.avg_memory_mb`、`inner_cte.memory_mb_range`、`inner_cte.memory_mb_variance`、`overall_avg.avg_of_avg_memory_mb`
- JOIN 连接｜预测 无 · 参考 `, (SELECT AVG(avg_memory_mb) AS avg_of_avg_memory_mb FROM inner_cte) AS overall_avg`、`JOIN INSTANCE_EXTRA AS ie ON i.UUID = ie.INSTANCE_UUID`
- WHERE 条件｜预测 `WHERE EXISTS(SELECT 1 FROM instance_extra AS e WHERE e.instance_uuid = i.uuid AND NOT NULLIF(TRIM(e.pci_requests), '') IS NULL)`、`WHERE e.instance_uuid = i.uuid AND NOT NULLIF(TRIM(e.pci_requests), '') IS NULL` · 参考 `WHERE ie.PCI_REQUESTS <> '[]'`
- GROUP BY 分组｜预测 `GROUP BY i.vm_state` · 参考 `GROUP BY i.VM_STATE`
- 窗口定义｜预测 `AVG(a) OVER ()` · 参考 无
- ORDER BY 顺序｜预测 无 · 参考 `ORDER BY memory_mb_range DESC`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
WITH s AS (SELECT i.vm_state,AVG(i.memory_mb) a,MAX(i.memory_mb)-MIN(i.memory_mb) r,VARIANCE(i.memory_mb) v FROM instances i WHERE EXISTS(SELECT 1 FROM instance_extra e WHERE e.instance_uuid=i.uuid AND NULLIF(TRIM(e.pci_requests),'') IS NOT NULL) GROUP BY i.vm_state) SELECT vm_state,a,r,v,AVG(a) OVER() FROM s
```

真实执行共 **8** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "13985.9841",
    97792,
    379487840.1841672,
    "14708.25140000"
  ],
  [
    "[文本省略]",
    "13207.0471",
    97792,
    315648121.24154973,
    "14708.25140000"
  ],
  [
    "[文本省略]",
    "11078.7336",
    97792,
    380235907.41902,
    "14708.25140000"
  ],
  [
    "[文本省略]",
    "22377.7391",
    97792,
    803104005.323252,
    "14708.25140000"
  ],
  [
    "[文本省略]",
    "32043.7073",
    97792,
    1386913498.2735388,
    "14708.25140000"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
WITH inner_cte AS ( SELECT i.VM_STATE AS vm_state, AVG(i.MEMORY_MB) AS avg_memory_mb, MAX(i.MEMORY_MB) - MIN(i.MEMORY_MB) AS memory_mb_range, VARIANCE(i.MEMORY_MB) AS memory_mb_variance FROM INSTANCES AS i JOIN INSTANCE_EXTRA AS ie ON i.UUID = ie.INSTANCE_UUID WHERE ie.PCI_REQUESTS <> '[]' GROUP BY i.VM_STATE ORDER BY memory_mb_range DESC ) SELECT inner_cte.vm_state, inner_cte.avg_memory_mb, inner_cte.memory_mb_range, inner_cte.memory_mb_variance, overall_avg.avg_of_avg_memory_mb FROM inner_cte JOIN ( SELECT AVG(avg_memory_mb) AS avg_of_avg_memory_mb FROM inner_cte ) AS overall_avg;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "18432.0000",
    15360,
    37748736.0,
    "18432.00000000"
  ]
]
```

**差异行集合对比（仅预测有 8 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    "[文本省略]",
    "13207.0471",
    97792,
    315648121.24154973,
    "14708.25140000"
  ],
  [
    "[文本省略]",
    "13708.8000",
    97792,
    670662492.1600001,
    "14708.25140000"
  ],
  [
    "[文本省略]",
    "11078.7336",
    97792,
    380235907.41902,
    "14708.25140000"
  ],
  [
    "[文本省略]",
    "32043.7073",
    97792,
    1386913498.2735388,
    "14708.25140000"
  ],
  [
    "[文本省略]",
    "4096.0000",
    0,
    0.0,
    "14708.25140000"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "[文本省略]",
    "18432.0000",
    15360,
    37748736.0,
    "18432.00000000"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　INSTANCE_EXTRA.PCI_REQUESTS 中 7171 条是 `[]`，77 条是 SQL NULL，只有 5 条是其他值。把 `[]` 视为非空文本会明显扩大样本。 原查询用了 NULLIF(TRIM(pci_requests),'')，误纳空 JSON 数组，得到 8 个状态。修订明确排掉 `[]`。然后对各 VM state 的均值再做无权平均。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
WITH b AS (SELECT i.vm_state,AVG(i.memory_mb) a,MAX(i.memory_mb)-MIN(i.memory_mb) r,VARIANCE(i.memory_mb) v FROM instances i JOIN instance_extra e ON e.instance_uuid=i.uuid WHERE e.pci_requests<>'[]' GROUP BY i.vm_state) SELECT vm_state,a,r,v,(SELECT AVG(a) FROM b) FROM b
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "18432.0000",
    15360,
    37748736.0,
    "18432.00000000"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
