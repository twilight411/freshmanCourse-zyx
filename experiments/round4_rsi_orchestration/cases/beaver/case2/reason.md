# BEAVER case2 · dw_real_24

**第 dw_real_24 题** · **dw · 高校数据仓库** · **难度未标注** · **incorrect** · **主因 Analytical & Structural**

[查看 dw E-R 图](../../erd/beaver-dw.md)

**Retrieve information about the IAP subjects, including their titles, categories, session titles, session start time, session end time, sponsor names, and total number of sessions.**

**中文题干**　查询 IAP 课程信息，包括活动标题、类别名称、场次标题、场次开始时间、场次结束时间、主办方名称以及总场次数。

**题目究竟想问啥**　实体为 IAP 课程明细及其类别、场次和主办方；输出 6 个明细属性及一个“总场次数”聚合指标，核心在于明确该计数应在哪个分组粒度上对 iap_subject_session_key 去重计数。

**题面或参考口径**　题面未明确“总场次数”应按活动、按学期×活动还是按返回的 6 项明细组合统计，库上两种写法均可区分。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`

**执行现象**　行数同为 797，返回值或类型不同（仅预测 115 行，仅参考 115 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `activity_title`、`iap_category_name`、`session_title`、`session_start_time`、`session_end_time`、`sponsor_name`、`cnt`（797 行 / 去重 797 行 / 含 NULL=是 / 15 ms），参考列 `ACTIVITY_TITLE`、`IAP_CATEGORY_NAME`、`SESSION_TITLE`、`SESSION_START_TIME`、`SESSION_END_TIME`、`SPONSOR_NAME`、`Total_Sessions`（797 行 / 去重 797 行 / 含 NULL=是 / 47 ms）。

原 SQL 先在 (term_code, activity_title) 粒度计算不同场次键数量，再回连明细表并广播到各行。参考 SQL 则直接按输出的 6 个明细列分组统计不同场次键，因此尽管两者都返回 797 行，总场次数的数值口径并不一致。

**事后复核结论**　修订版去掉按学期与活动预聚合的 CTE，改为连接四张表后直接按 6 个输出列 GROUP BY 并计算 COUNT(DISTINCT s.iap_subject_session_key)，与参考 SQL 保持同一分组层级且同样返回 797 行。

### 实库数据验证证据

- 修订查询返回 797 行 / 去重 797 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 聚合粒度选择偏差（活动×学期层 vs 6 列输出明细层）
- 预聚合回连广播改变了目标指标的统计口径
- 行数相同（797 行）掩盖了聚合列数值差异

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- SELECT 输出｜预测 `d.activity_title`、`c.iap_category_name`、`s.session_title`、`s.session_start_time`、`s.session_end_time`、`p.sponsor_name`、`n.cnt` · 参考 `isd.ACTIVITY_TITLE`、`isc.IAP_CATEGORY_NAME`、`iss.SESSION_TITLE`、`iss.SESSION_START_TIME`、`iss.SESSION_END_TIME`、`isp.SPONSOR_NAME`、`COUNT(DISTINCT iss.IAP_SUBJECT_SESSION_KEY) AS Total_Sessions`
- JOIN 连接｜预测 `JOIN iap_subject_category AS c USING (iap_subject_category_key)`、`JOIN iap_subject_session AS s USING (iap_subject_session_key)`、`JOIN iap_subject_sponsor AS p USING (iap_subject_sponsor_key)`、`JOIN n ON n.term_code = d.term_code AND n.activity_title = d.activity_title` · 参考 `JOIN IAP_SUBJECT_CATEGORY AS isc ON isd.IAP_SUBJECT_CATEGORY_KEY = isc.IAP_SUBJECT_CATEGORY_KEY`、`JOIN IAP_SUBJECT_SESSION AS iss ON isd.IAP_SUBJECT_SESSION_KEY = iss.IAP_SUBJECT_SESSION_KEY`、`JOIN IAP_SUBJECT_SPONSOR AS isp ON isd.IAP_SUBJECT_SPONSOR_KEY = isp.IAP_SUBJECT_SPONSOR_KEY`
- GROUP BY 分组｜预测 `GROUP BY term_code, activity_title` · 参考 `GROUP BY isd.ACTIVITY_TITLE, isc.IAP_CATEGORY_NAME, iss.SESSION_TITLE, iss.SESSION_START_TIME, iss.SESSION_END_TIME, isp.SPONSOR_NAME`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
WITH n AS (SELECT term_code,activity_title,COUNT(DISTINCT iap_subject_session_key) cnt FROM iap_subject_detail GROUP BY term_code,activity_title) SELECT DISTINCT d.activity_title,c.iap_category_name,s.session_title,s.session_start_time,s.session_end_time,p.sponsor_name,n.cnt FROM iap_subject_detail d JOIN iap_subject_category c USING(iap_subject_category_key) JOIN iap_subject_session s USING(iap_subject_session_key) JOIN iap_subject_sponsor p USING(iap_subject_sponsor_key) JOIN n ON n.term_code=d.term_code AND n.activity_title=d.activity_title
```

真实执行共 **797** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT isd.ACTIVITY_TITLE, isc.IAP_CATEGORY_NAME, iss.SESSION_TITLE, iss.SESSION_START_TIME, iss.SESSION_END_TIME, isp.SPONSOR_NAME, COUNT(distinct iss.IAP_SUBJECT_SESSION_KEY) AS Total_Sessions FROM IAP_SUBJECT_DETAIL isd JOIN IAP_SUBJECT_CATEGORY isc ON isd.IAP_SUBJECT_CATEGORY_KEY = isc.IAP_SUBJECT_CATEGORY_KEY JOIN IAP_SUBJECT_SESSION iss ON isd.IAP_SUBJECT_SESSION_KEY = iss.IAP_SUBJECT_SESSION_KEY JOIN IAP_SUBJECT_SPONSOR isp ON isd.IAP_SUBJECT_SPONSOR_KEY = isp.IAP_SUBJECT_SPONSOR_KEY GROUP BY isd.ACTIVITY_TITLE, isc.IAP_CATEGORY_NAME, iss.SESSION_TITLE, iss.SESSION_START_TIME, iss.SESSION_END_TIME, isp.SPONSOR_NAME;
```

真实执行共 **797** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ]
]
```

**差异行集合对比（仅预测有 115 行，仅参考有 115 行）**

仅原查询出现的行（样例）

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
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
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    1
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　返回六项明细和一个会话计数。先确定‘总会话数’是每个活动、每个学期的活动，还是返回的明细组合？ 我先在活动×学期层求计数，再把它广播到明细。参考按活动、类别、会话名、开始结束时间及主办者分组，并在这一层数不同会话键。修订到参考的分组层。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT d.activity_title,c.iap_category_name,s.session_title,s.session_start_time,s.session_end_time,p.sponsor_name,COUNT(DISTINCT s.iap_subject_session_key) FROM iap_subject_detail d JOIN iap_subject_category c USING(iap_subject_category_key) JOIN iap_subject_session s USING(iap_subject_session_key) JOIN iap_subject_sponsor p USING(iap_subject_sponsor_key) GROUP BY d.activity_title,c.iap_category_name,s.session_title,s.session_start_time,s.session_end_time,p.sponsor_name
```

真实执行共 **797** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    3
  ],
  [
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    "[文本省略]",
    2
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
