# BEAVER case8 · neutron_550

**第 neutron_550 题** · **neutron · OpenStack 网络** · **难度未标注** · **incorrect** · **主因 Analytical & Structural**

[查看 neutron E-R 图](../../erd/beaver-neutron.md)

**For networks that are ACTIVE and belong to tenant ID '98333a1a28e746fa8c629c83a818ad57', list the network name, tenant ID, and the standard attributes resource type, along with the running sum of MTU values within each admin_state_up group ordered by MTU. Do not return any rounded answers.**

**中文题干**　对于状态为 ACTIVE 且属于租户 ID '98333a1a28e746fa8c629c83a818ad57' 的网络，列出网络名称、租户 ID、标准属性资源类型，以及在每个 admin_state_up 分组内按 MTU 排序的 MTU 累计和。不要对结果四舍五入。

**题目究竟想问啥**　实体为指定租户下处于 ACTIVE 状态的网络及其标准属性；在每个 admin_state_up 分区内按 MTU 排序计算累计和（running sum），输出 6 行明细与累计值。

**题面或参考口径**　题面未明确 MTU 同值时累计和应逐行递增（ROWS）还是同值共享累计量（MySQL 省略框架时的默认 RANGE）。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`

**执行现象**　行数同为 6，返回值或类型不同（仅预测 2 行，仅参考 2 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `name`、`tenant_id`、`resource_type`、`SUM(n.mtu) OVER(PARTITION BY n.admin_state_up ORDER BY n.mtu ROWS UNBOUNDED PRECEDING)`（6 行 / 去重 6 行 / 含 NULL=是 / 0 ms），参考列 `network_name`、`TENANT_ID`、`RESOURCE_TYPE`、`window_column`（6 行 / 去重 6 行 / 含 NULL=是 / 16 ms）。

原 SQL 在窗口函数中显式写了 ROWS UNBOUNDED PRECEDING，对三个 MTU 同为 8958 的并列行逐行累加得到 8958、17916、26874。参考 SQL 省略了窗口框架子句，在 MySQL 中默认采用 RANGE 语义，将同值 peer 合并累计使三行均输出 26874。

**事后复核结论**　修订版仅将窗口框架由 ROWS UNBOUNDED PRECEDING 改为显式 RANGE UNBOUNDED PRECEDING，其余表连接、过滤、分区与排序均不变，验证了 6 行结果中单处框架语义差异。

### 实库数据验证证据

- 修订查询返回 6 行 / 去重 6 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 原本地逐题审计还做过「同 MTU 并列时 ROWS 与 RANGE 不同」探针，返回 6 行。

### 细粒度错因拆解

- 窗口框架 ROWS 与默认 RANGE 在并列值（peer）上的累加语义差异
- 排序键 MTU 存在三个 8958 的重复值且缺少次级排序键

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- SELECT 输出｜预测 `n.name`、`n.tenant_id`、`a.resource_type`、`SUM(n.mtu) OVER (PARTITION BY n.admin_state_up ORDER BY n.mtu ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)` · 参考 `n.NAME AS network_name`、`n.TENANT_ID`、`sa.RESOURCE_TYPE`、`SUM(n.MTU) OVER (PARTITION BY n.ADMIN_STATE_UP ORDER BY n.MTU) AS window_column`
- JOIN 连接｜预测 `JOIN standardattributes AS a ON a.id = n.standard_attr_id` · 参考 `JOIN STANDARDATTRIBUTES AS sa ON sa.ID = n.STANDARD_ATTR_ID`
- WHERE 条件｜预测 `WHERE n.status = 'ACTIVE' AND n.tenant_id = '98333a1a28e746fa8c629c83a818ad57'` · 参考 `WHERE n.STATUS = 'ACTIVE' AND n.TENANT_ID IN ('98333a1a28e746fa8c629c83a818ad57')`
- 窗口定义｜预测 `SUM(n.mtu) OVER (PARTITION BY n.admin_state_up ORDER BY n.mtu ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)` · 参考 `SUM(n.MTU) OVER (PARTITION BY n.ADMIN_STATE_UP ORDER BY n.MTU)`
- ORDER BY 顺序｜预测 `ORDER BY n.mtu` · 参考 `ORDER BY n.MTU`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
SELECT n.name,n.tenant_id,a.resource_type,SUM(n.mtu) OVER(PARTITION BY n.admin_state_up ORDER BY n.mtu ROWS UNBOUNDED PRECEDING) FROM networks n JOIN standardattributes a ON a.id=n.standard_attr_id WHERE n.status='ACTIVE' AND n.tenant_id='98333a1a28e746fa8c629c83a818ad57'
```

真实执行共 **6** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "8958"
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "17916"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT n.NAME AS network_name, n.TENANT_ID, sa.RESOURCE_TYPE, SUM(n.MTU) OVER (PARTITION BY n.ADMIN_STATE_UP ORDER BY n.MTU) AS window_column FROM NETWORKS AS n JOIN STANDARDATTRIBUTES AS sa ON sa.ID = n.STANDARD_ATTR_ID WHERE n.STATUS = 'ACTIVE' AND n.TENANT_ID IN ('98333a1a28e746fa8c629c83a818ad57');
```

真实执行共 **6** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "26874"
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "26874"
  ]
]
```

**差异行集合对比（仅预测有 2 行，仅参考有 2 行）**

仅原查询出现的行（样例）

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "17916"
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "8958"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "26874"
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "26874"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　固定同一 tenant、活动网络和 admin_state_up 分区，只换窗口的 ROWS 与 RANGE。三个 8958 MTU 的同值行在 RANGE 中都给出 26874，ROWS 则给出 8958、17916、26874。 初答显式 ROWS，参考省略 frame，MySQL 默认 RANGE。修订显式 RANGE，保留分区、排序、表与过滤，验证单处差异。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT n.name,n.tenant_id,a.resource_type,SUM(n.mtu) OVER(PARTITION BY n.admin_state_up ORDER BY n.mtu RANGE UNBOUNDED PRECEDING) FROM networks n JOIN standardattributes a ON a.id=n.standard_attr_id WHERE n.status='ACTIVE' AND n.tenant_id='98333a1a28e746fa8c629c83a818ad57'
```

真实执行共 **6** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    null
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "26874"
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "26874"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
