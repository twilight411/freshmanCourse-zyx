# BEAVER case9 · nova_395

**第 nova_395 题** · **nova · OpenStack 计算** · **难度未标注** · **incorrect** · **主因 Analytical & Structural**

[查看 nova E-R 图](../../erd/beaver-nova.md)

**For each VM state, list the VM state, the total number of instances that are on host 'blaze8-12' and have at least one instance system metadata entry where the metadata key is 'image_image_type', and the number of distinct users for those instances. Do not repeat the VM state if it is the same as the previous row. Include a grand total row. Do not return any rounded answers.**

**中文题干**　针对每种虚拟机状态，列出虚拟机状态、位于主机 'blaze8-12' 且至少有一条键为 'image_image_type' 的实例系统元数据记录的实例总数，以及这些实例的不同用户数。若虚拟机状态与前一行相同则不重复显示。包含总计行。不要对结果四舍五入。

**题目究竟想问啥**　实体为指定主机上具备特定系统元数据资格的虚拟机实例；按 vm_state 分组统计实例数与去重用户数，同时生成跨状态重新去重用户数的总计行并按要求格式化状态列。

**题面或参考口径**　题面只要求包含 grand total row，未规定总计行在 vm_state 列的展示文本，参考 SQL 将其指定为 'TOTAL' 而非 ROLLUP 默认的 NULL。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`

**执行现象**　行数同为 4，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `vm_state`、`COUNT(*)`、`COUNT(DISTINCT i.user_id)`（4 行 / 去重 4 行 / 含 NULL=是 / 16 ms），参考列 `vm_state`、`total_instances`、`distinct_users`（4 行 / 去重 4 行 / 含 NULL=否 / 16 ms）。

原 SQL 用 ROLLUP 生成总计，vm_state 仍为 NULL。参考要求显示 TOTAL，实际差异集中在总计行。修订还显式按实例 UUID 去重。

**事后复核结论**　用 GROUPING() 区分 ROLLUP 行并显示 TOTAL，实例按 UUID 去重。四条输出与参考结果集一致。

### 实库数据验证证据

- 修订查询返回 4 行 / 去重 4 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 未用 GROUPING() 识别 WITH ROLLUP 汇总行并转换为 'TOTAL' 标签
- 实例计数未显式采用 COUNT(DISTINCT i.uuid)

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- SELECT 输出｜预测 `i.vm_state`、`COUNT(*)`、`COUNT(DISTINCT i.user_id)` · 参考 `CASE WHEN LAG(vm_state_name) OVER (ORDER BY vm_state_sort, vm_state_name) = vm_state_name THEN NULL ELSE vm_state_name END AS vm_state`、`total_instances`、`distinct_users`
- JOIN 连接｜预测 无 · 参考 `` JOIN INSTANCE_SYSTEM_METADATA AS ism ON i.UUID = ism.INSTANCE_UUID AND ism.`KEY` = 'image_image_type' ``、`CROSS JOIN inner_cte`、`JOIN INSTANCE_SYSTEM_METADATA AS ism ON i.UUID = ism.INSTANCE_UUID`
- WHERE 条件｜预测 `` WHERE i.host = 'blaze8-12' AND EXISTS(SELECT 1 FROM instance_system_metadata AS m WHERE m.instance_uuid = i.uuid AND m.`key` = 'image_image_type') ``、`` WHERE m.instance_uuid = i.uuid AND m.`key` = 'image_image_type' `` · 参考 `WHERE i.HOST = 'blaze8-12'`、`` WHERE i.VM_STATE = 'shelved_offloaded' AND i.HOST = 'blaze8-12' AND ism.`KEY` = 'image_image_type' ``
- GROUP BY 分组｜预测 `GROUP BY i.vm_state WITH ROLLUP` · 参考 `GROUP BY i.VM_STATE WITH ROLLUP`
- 窗口定义｜预测 无 · 参考 `LAG(vm_state_name) OVER (ORDER BY vm_state_sort, vm_state_name)`
- ORDER BY 顺序｜预测 无 · 参考 `ORDER BY vm_state_sort, vm_state_name`、`ORDER BY vm_state_sort, vm_state_name`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
SELECT i.vm_state,COUNT(*),COUNT(DISTINCT i.user_id) FROM instances i WHERE i.host='blaze8-12' AND EXISTS(SELECT 1 FROM instance_system_metadata m WHERE m.instance_uuid=i.uuid AND m.`key`='image_image_type') GROUP BY i.vm_state WITH ROLLUP
```

真实执行共 **4** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    36,
    16
  ],
  [
    "[文本省略]",
    108,
    30
  ],
  [
    "[文本省略]",
    9,
    7
  ],
  [
    null,
    153,
    46
  ]
]
```

### 参考答案 SQL（Gold）

```sql
WITH inner_cte AS ( SELECT COUNT(*) AS shelved_instances_with_image_type_metadata FROM INSTANCES i JOIN INSTANCE_SYSTEM_METADATA ism ON i.UUID = ism.INSTANCE_UUID WHERE i.VM_STATE = 'shelved_offloaded' AND i.HOST = 'blaze8-12' AND ism.KEY = 'image_image_type' ) SELECT CASE WHEN LAG(vm_state_name) OVER (ORDER BY vm_state_sort, vm_state_name) = vm_state_name THEN NULL ELSE vm_state_name END AS vm_state, total_instances, distinct_users FROM ( SELECT CASE WHEN GROUPING(i.VM_STATE) = 1 THEN 'zzz' ELSE i.VM_STATE END AS vm_state_sort, CASE WHEN GROUPING(i.VM_STATE) = 1 THEN 'TOTAL' ELSE i.VM_STATE END AS vm_state_name, COUNT(DISTINCT i.UUID) AS total_instances, COUNT(DISTINCT i.USER_ID) AS distinct_users FROM INSTANCES i JOIN INSTANCE_SYSTEM_METADATA ism ON i.UUID = ism.INSTANCE_UUID AND ism.KEY = 'image_image_type' CROSS JOIN inner_cte WHERE i.HOST = 'blaze8-12' GROUP BY i.VM_STATE WITH ROLLUP ) AS tbltmp ORDER BY vm_state_sort, vm_state_name;
```

真实执行共 **4** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    36,
    16
  ],
  [
    "[文本省略]",
    108,
    30
  ],
  [
    "[文本省略]",
    9,
    7
  ],
  [
    "[文本省略]",
    153,
    46
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    null,
    153,
    46
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "[文本省略]",
    153,
    46
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　metadata 是实例资格，COUNT DISTINCT UUID 保留实例粒度。GRAND TOTAL 对原始合格集合重算 distinct user，不能把各状态的 distinct count 相加。 初答 ROLLUP 计算总计但给状态列 NULL。修订用 GROUPING 识别总计，将其标成 TOTAL，并显式以 UUID 去重。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT IF(GROUPING(i.vm_state)=1,'TOTAL',i.vm_state),COUNT(DISTINCT i.uuid),COUNT(DISTINCT i.user_id) FROM instances i WHERE i.host='blaze8-12' AND EXISTS(SELECT 1 FROM instance_system_metadata m WHERE m.instance_uuid=i.uuid AND m.`key`='image_image_type') GROUP BY i.vm_state WITH ROLLUP
```

真实执行共 **4** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    36,
    16
  ],
  [
    "[文本省略]",
    108,
    30
  ],
  [
    "[文本省略]",
    9,
    7
  ],
  [
    "[文本省略]",
    153,
    46
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
