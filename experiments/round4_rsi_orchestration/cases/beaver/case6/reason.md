# BEAVER case6 · neutron_258

**第 neutron_258 题** · **neutron · OpenStack 网络** · **难度未标注** · **incorrect** · **主因 Analytical & Structural**

[查看 neutron E-R 图](../../erd/beaver-neutron.md)

**For load balancers provided by “haproxy”, list only those whose total connections are greater than the average total connections across all “haproxy” load balancers, and return the load balancer name, VIP address, bytes in, total connections, and the same row number ordered by load balancer name using a window frame of 2 preceding and 1 following rows. Do not return any rounded answers.**

**中文题干**　对于由“haproxy”提供的负载均衡器，仅列出总连接数大于所有“haproxy”负载均衡器平均总连接数的记录，返回负载均衡器名称、VIP 地址、入站字节数、总连接数，以及按负载均衡器名称排序、窗口范围为前 2 行到后 1 行的行号。不要对结果四舍五入。

**题目究竟想问啥**　实体为 haproxy 厂商提供的负载均衡器及其统计数据；需在全部 haproxy 记录上计算平均总连接数并筛选高于均值的记录，同时返回按名称排序的 ROW_NUMBER() 行号。

**题面或参考口径**　题面未显式说明 ROW_NUMBER() 应在过滤前（全量 haproxy 队列）还是过滤后计算，且附带了对 ROW_NUMBER() 无实际影响的滑动窗口框架描述。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`

**执行现象**　行数同为 4，返回值或类型不同（仅预测 4 行，仅参考 4 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `name`、`vip_address`、`bytes_in`、`total_connections`、`ROW_NUMBER() OVER(ORDER BY name ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING)`（4 行 / 去重 4 行 / 含 NULL=否 / 0 ms），参考列 `loadbalancer_name`、`vip_address`、`bytes_in`、`total_connections`、`window_column`（4 行 / 去重 4 行 / 含 NULL=否 / 16 ms）。

原查询先计算 HAProxy 总体均值，再筛选超过均值的记录，最后执行 ROW_NUMBER()。第一条保留行在原始队列排第 2，筛选后被重编号为第 1，四条返回行的结果集随之改变。

**事后复核结论**　在阈值过滤前对完整 HAProxy 队列按名称编号，再筛出超过均值的记录。第一条保留行显示为 2，与参考一致。

### 实库数据验证证据

- 修订查询返回 4 行 / 去重 4 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 原本地逐题审计还做过「编号先行与筛选先行的差异」探针，返回 4 行。

### 细粒度错因拆解

- 窗口函数 ROW_NUMBER() 与阈值过滤 WHERE 的执行顺序颠倒
- 过滤后重排导致保留记录丢失其在全量厂商队列中的原始序号

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- SELECT 输出｜预测 `name`、`vip_address`、`bytes_in`、`total_connections`、`ROW_NUMBER() OVER (ORDER BY name ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING)` · 参考 `i.loadbalancer_name`、`i.vip_address`、`i.bytes_in`、`i.total_connections`、`i.window_column`
- JOIN 连接｜预测 `JOIN lbaas_loadbalancer_statistics AS s ON s.loadbalancer_id = l.id` · 参考 `JOIN LBAAS_LOADBALANCERS AS lb2 ON lb2.NAME = i.loadbalancer_name AND lb2.VIP_ADDRESS = i.vip_address`、`JOIN PROVIDERRESOURCEASSOCIATIONS AS pra2 ON lb2.ID = pra2.RESOURCE_ID`、`JOIN LBAAS_LOADBALANCERS AS lb ON stats.LOADBALANCER_ID = lb.ID`、`JOIN PROVIDERRESOURCEASSOCIATIONS AS pra ON lb.ID = pra.RESOURCE_ID`、`JOIN LBAAS_LOADBALANCERS AS lb ON stats.LOADBALANCER_ID = lb.ID`、`JOIN PROVIDERRESOURCEASSOCIATIONS AS pra ON lb.ID = pra.RESOURCE_ID`
- WHERE 条件｜预测 `WHERE total_connections > a`、`WHERE EXISTS(SELECT 1 FROM providerresourceassociations AS p WHERE p.resource_id = l.id AND p.provider_name = 'haproxy')`、`WHERE p.resource_id = l.id AND p.provider_name = 'haproxy'` · 参考 `WHERE i.total_connections > (SELECT avg_total_connections FROM ProviderAverages WHERE ProviderAverages.PROVIDER_NAME = pra2.PROVIDER_NAME)`、`WHERE pra.PROVIDER_NAME = 'haproxy'`、`WHERE ProviderAverages.PROVIDER_NAME = pra2.PROVIDER_NAME`
- GROUP BY 分组｜预测 无 · 参考 `GROUP BY pra.PROVIDER_NAME`
- 窗口定义｜预测 `ROW_NUMBER() OVER (ORDER BY name ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING)`、`AVG(s.total_connections) OVER ()` · 参考 `ROW_NUMBER() OVER (ORDER BY lb.NAME ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING)`
- ORDER BY 顺序｜预测 `ORDER BY name` · 参考 `ORDER BY i.loadbalancer_name`、`ORDER BY lb.NAME`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
WITH s AS (SELECT l.name,l.vip_address,s.bytes_in,s.total_connections,AVG(s.total_connections) OVER() a FROM lbaas_loadbalancers l JOIN lbaas_loadbalancer_statistics s ON s.loadbalancer_id=l.id WHERE EXISTS(SELECT 1 FROM providerresourceassociations p WHERE p.resource_id=l.id AND p.provider_name='haproxy')) SELECT name,vip_address,bytes_in,total_connections,ROW_NUMBER() OVER(ORDER BY name ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING) FROM s WHERE total_connections>a
```

真实执行共 **4** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    3716370,
    20412,
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2692581,
    14349,
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    3125949,
    14698,
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2933704,
    15628,
    4
  ]
]
```

### 参考答案 SQL（Gold）

```sql
WITH inner_cte AS ( SELECT lb.NAME AS loadbalancer_name, lb.VIP_ADDRESS AS vip_address, stats.BYTES_IN AS bytes_in, stats.TOTAL_CONNECTIONS AS total_connections, ROW_NUMBER() OVER ( ORDER BY lb.NAME ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING ) AS window_column FROM LBAAS_LOADBALANCER_STATISTICS AS stats JOIN LBAAS_LOADBALANCERS AS lb ON stats.LOADBALANCER_ID = lb.ID JOIN PROVIDERRESOURCEASSOCIATIONS AS pra ON lb.ID = pra.RESOURCE_ID WHERE pra.PROVIDER_NAME = 'haproxy' ), ProviderAverages AS ( SELECT pra.PROVIDER_NAME, AVG(stats.TOTAL_CONNECTIONS) AS avg_total_connections FROM LBAAS_LOADBALANCER_STATISTICS AS stats JOIN LBAAS_LOADBALANCERS AS lb ON stats.LOADBALANCER_ID = lb.ID JOIN PROVIDERRESOURCEASSOCIATIONS AS pra ON lb.ID = pra.RESOURCE_ID GROUP BY pra.PROVIDER_NAME ) SELECT i.loadbalancer_name, i.vip_address, i.bytes_in, i.total_connections, i.window_column FROM inner_cte i JOIN LBAAS_LOADBALANCERS lb2 ON lb2.NAME = i.loadbalancer_name AND lb2.VIP_ADDRESS = i.vip_address JOIN PROVIDERRESOURCEASSOCIATIONS pra2 ON lb2.ID = pra2.RESOURCE_ID WHERE i.total_connections > ( SELECT avg_total_connections FROM ProviderAverages WHERE ProviderAverages.PROVIDER_NAME = pra2.PROVIDER_NAME ) ORDER BY i.loadbalancer_name;
```

真实执行共 **4** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    3716370,
    20412,
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2692581,
    14349,
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    3125949,
    14698,
    4
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2933704,
    15628,
    5
  ]
]
```

**差异行集合对比（仅预测有 4 行，仅参考有 4 行）**

仅原查询出现的行（样例）

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    3716370,
    20412,
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2692581,
    14349,
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    3125949,
    14698,
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2933704,
    15628,
    4
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    3716370,
    20412,
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2692581,
    14349,
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    3125949,
    14698,
    4
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2933704,
    15628,
    5
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　用供应商关系表限定 HAProxy。在全量厂商队列上计算 ROW_NUMBER，再应用均值阈值。第一条保留记录的行号由 1 修正为 2。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
WITH b AS (SELECT l.name,l.vip_address,s.bytes_in,s.total_connections,AVG(s.total_connections) OVER() avg_n,ROW_NUMBER() OVER(ORDER BY l.name) rn FROM lbaas_loadbalancers l JOIN lbaas_loadbalancer_statistics s ON s.loadbalancer_id=l.id WHERE EXISTS(SELECT 1 FROM providerresourceassociations p WHERE p.resource_id=l.id AND p.provider_name='haproxy')) SELECT name,vip_address,bytes_in,total_connections,rn FROM b WHERE total_connections>avg_n ORDER BY name
```

真实执行共 **4** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    3716370,
    20412,
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2692581,
    14349,
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    3125949,
    14698,
    4
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2933704,
    15628,
    5
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
