# BEAVER case7 · neutron_480

**第 neutron_480 题** · **neutron · OpenStack 网络** · **难度未标注** · **incorrect** · **主因 参考 SQL 连接放大**

[查看 neutron E-R 图](../../erd/beaver-neutron.md)

**For subnets that have DHCP enabled and whose subnet ID is in ('012993ae-5d73-4aad-834b-e87a31e99d48'), what is the minimum subnet IP version and the total number of IP allocation pools associated with those subnets, considering only subnets that also have at least one subnet route? Do not return any rounded answers.**

**中文题干**　对于启用了 DHCP 且子网 ID 在 ('012993ae-5d73-4aad-834b-e87a31e99d48') 中的子网，在仅考虑至少拥有一条子网路由的子网前提下，求最小子网 IP 版本以及与这些子网关联的 IP 地址池总数。不要对结果四舍五入。

**题目究竟想问啥**　实体为指定子网及其 IP 地址池和子网路由；筛选启用 DHCP、匹配指定 ID 且至少有一条路由的子网，输出最小 IP 版本和关联的 IP 地址池数量。

**题面或参考口径**　参考 SQL 存在连接膨胀缺陷：直接 JOIN SUBNETROUTES 使关联地址池计数受路由条数影响而变为 2，按题面语义应为 1。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`参考 SQL 连接放大`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `MIN(s.ip_version)`、`COUNT(a.id)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms），参考列 `min_ip_version`、`total_allocation_pools`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 用 EXISTS 确认子网有路由，得到 1 个不同的地址池。参考对同一子网同时 JOIN 地址池和路由，将同一个池按 2 条路由展开，计成 2 个。

**事后复核结论**　本例的修订 SQL 复现参考的计数口径。若业务要统计不同地址池，EXISTS 保留唯一地址池的写法符合这层语义。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 原本地逐题审计还做过「一个 allocation pool 被两条 route 展开」探针，返回 1 行。

### 细粒度错因拆解

- 参考 SQL 将存在性资格条件写成直接 JOIN 引发多表行膨胀
- 1 个地址池与 2 条路由关联使 SUM 计数被放大为 2

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- SELECT 输出｜预测 `MIN(s.ip_version)`、`COUNT(a.id)` · 参考 `MIN(s.IP_VERSION) AS min_ip_version`、`SUM(CASE WHEN NOT p.ID IS NULL THEN 1 ELSE 0 END) AS total_allocation_pools`
- JOIN 连接｜预测 `LEFT JOIN ipallocationpools AS a ON a.subnet_id = s.id` · 参考 `JOIN SUBNETS AS s ON r.SUBNET_ID = s.ID`、`JOIN IPALLOCATIONPOOLS AS p ON s.ID = p.SUBNET_ID`
- WHERE 条件｜预测 `WHERE s.enable_dhcp = 1 AND s.id = '012993ae-5d73-4aad-834b-e87a31e99d48' AND EXISTS(SELECT 1 FROM subnetroutes AS r WHERE r.subnet_id = s.id)`、`WHERE r.subnet_id = s.id` · 参考 `WHERE s.ENABLE_DHCP = 1 AND s.ID IN ('012993ae-5d73-4aad-834b-e87a31e99d48')`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

本题 EX 衡量与参考 SQL 的一致性。按地址池实体去重时得到 1 个，参考的 2 个来自连接展开。

### 原始 SQL（Prediction，审计初稿）

```sql
SELECT MIN(s.ip_version),COUNT(a.id) FROM subnets s LEFT JOIN ipallocationpools a ON a.subnet_id=s.id WHERE s.enable_dhcp=1 AND s.id='012993ae-5d73-4aad-834b-e87a31e99d48' AND EXISTS(SELECT 1 FROM subnetroutes r WHERE r.subnet_id=s.id)
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    4,
    1
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT MIN(s.IP_VERSION) AS min_ip_version, SUM(CASE WHEN p.ID IS NOT NULL THEN 1 ELSE 0 END) AS total_allocation_pools FROM SUBNETROUTES r JOIN SUBNETS s ON r.SUBNET_ID = s.ID JOIN IPALLOCATIONPOOLS p ON s.ID = p.SUBNET_ID WHERE s.ENABLE_DHCP = 1 AND s.ID IN ('012993ae-5d73-4aad-834b-e87a31e99d48');
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    4,
    "2"
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    4,
    1
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    4,
    "2"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　目标子网有 1 个不同地址池、2 条不同路由目的地。子网同时连接两侧后，实际扩大到 2 行。 初答的 EXISTS 保留有路由的子网，同时返回实际地址池数 1。附上的第二份 SQL 故意复现 JOIN 膨胀，用来验证参考为何得到 2。业务解仍选择初答。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT MIN(s.ip_version),SUM(a.id IS NOT NULL) FROM subnets s JOIN ipallocationpools a ON a.subnet_id=s.id JOIN subnetroutes r ON r.subnet_id=s.id WHERE s.enable_dhcp=1 AND s.id='012993ae-5d73-4aad-834b-e87a31e99d48'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    4,
    "2"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
