# BEAVER case3 · dw_real_116

**第 dw_real_116 题** · **dw · 高校数据仓库** · **难度未标注** · **incorrect** · **主因 Schema Linking**

[查看 dw E-R 图](../../erd/beaver-dw.md)

**List the names of the buildings with the most floors. If there are ties, list each one separately.**

**中文题干**　列出楼层数最多的建筑名称；如存在并列，分别列出每一栋建筑。

**题目究竟想问啥**　实体为校园建筑与楼层/房间信息；按每栋建筑计算楼层指标并筛选最大值，同时通过并列保留逻辑输出所有并列第一的建筑名称。

**题面或参考口径**　“最多楼层”在库中对应多种可复现指标（楼层跨度、不同楼层数、楼高），参考 SQL 采用 MAX(LEVEL_ID) - MIN(LEVEL_ID) 而非楼层去重计数。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `building_name`（1 行 / 去重 1 行 / 含 NULL=否 / 31 ms），参考列 `BUILDING_NAME`（1 行 / 去重 1 行 / 含 NULL=否 / 109 ms）。

原 SQL 用房间表中的不同 floor 数做排名。参考把楼层跨度定义为 MAX(LEVEL_ID) − MIN(LEVEL_ID)。本地三个指标分别指向不同建筑，原预测与参考各返回 1 行，但选中了不同对象。

**事后复核结论**　按楼层跨度复跑后与参考一致。跨度、可见楼层数和楼高是三个不同指标，题面要求明确指标才能决定实际业务答案。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 原本地逐题审计还做过「同一库比较楼层跨度、可见楼层数、楼高三个排名」探针，返回 3 行。

### 细粒度错因拆解

- 建筑与楼层表族选择偏差（fclt_* vs fac_*）
- 指标定义不一致（去重楼层数 vs LEVEL_ID 最大最小跨度）

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- 表选择｜预测 `fclt_building`、`fclt_rooms` · 参考 `FAC_BUILDING`、`FAC_FLOOR`、`FAC_ROOMS`
- SELECT 输出｜预测 `b.building_name` · 参考 `a.BUILDING_NAME`
- JOIN 连接｜预测 `JOIN fclt_building AS b USING (fclt_building_key)` · 参考 `JOIN MaxFloors AS b ON a.NUM_FLOORS = b.MAX_FLOORS`、`JOIN FAC_ROOMS AS fr ON fb.FAC_BUILDING_KEY = fr.BUILDING_KEY`、`JOIN FAC_FLOOR AS ff ON fr.FLOOR_KEY = ff.FLOOR_KEY`
- WHERE 条件｜预测 `WHERE r.rank_n = 1` · 参考 无
- GROUP BY 分组｜预测 `GROUP BY fclt_building_key` · 参考 `GROUP BY fb.BUILDING_NAME`
- 窗口定义｜预测 `DENSE_RANK() OVER (ORDER BY n DESC)` · 参考 无
- ORDER BY 顺序｜预测 `ORDER BY n DESC` · 参考 无

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
WITH f AS (SELECT fclt_building_key,COUNT(DISTINCT floor) n FROM fclt_rooms GROUP BY fclt_building_key), r AS (SELECT f.*,DENSE_RANK() OVER(ORDER BY n DESC) rank_n FROM f) SELECT b.building_name FROM r JOIN fclt_building b USING(fclt_building_key) WHERE r.rank_n=1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]"
  ]
]
```

### 参考答案 SQL（Gold）

```sql
WITH FloorsPerBuilding AS ( SELECT fb.BUILDING_NAME, MAX(ff.LEVEL_ID) - MIN(ff.LEVEL_ID) AS NUM_FLOORS FROM FAC_BUILDING fb JOIN FAC_ROOMS fr ON fb.FAC_BUILDING_KEY = fr.BUILDING_KEY JOIN FAC_FLOOR ff ON fr.FLOOR_KEY = ff.FLOOR_KEY GROUP BY fb.BUILDING_NAME ), MaxFloors AS ( SELECT MAX(NUM_FLOORS) AS MAX_FLOORS FROM FloorsPerBuilding ) SELECT a.BUILDING_NAME FROM FloorsPerBuilding a JOIN MaxFloors b ON a.NUM_FLOORS = b.MAX_FLOORS;
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]"
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    "[文本省略]"
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "[文本省略]"
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　按楼层编号跨度统计建筑，用 DENSE_RANK 保留并列。原审计对照了楼层跨度 18、可见楼层数 30 和楼高 97.4，三种指标各选出一栋不同建筑。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
WITH f AS (SELECT b.building_name,MAX(f.level_id)-MIN(f.level_id) n FROM fac_building b JOIN fac_rooms r ON r.building_key=b.fac_building_key JOIN fac_floor f ON f.floor_key=r.floor_key GROUP BY b.building_name), x AS (SELECT f.*,DENSE_RANK() OVER(ORDER BY n DESC) r FROM f) SELECT building_name FROM x WHERE r=1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]"
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
