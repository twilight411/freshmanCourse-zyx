# BEAVER case1 · dw_real_2

**第 dw_real_2 题** · **dw · 高校数据仓库** · **难度未标注** · **incorrect** · **主因 Schema Linking**

[查看 dw E-R 图](../../erd/beaver-dw.md)

**List the unique course instructor names, course titles, and the amount of material for each course instructor key and the key of subject offered.**

**中文题干**　列出唯一的授课教师姓名、课程标题，以及按每个授课教师键和开设课程键统计的材料数量。

**题目究竟想问啥**　实体为图书馆教参预约明细及关联的教师与开设课程；按每个 (library_course_instructor_key, library_subject_offered_key) 粒度计算材料数量，最终仅输出教师姓名、课程标题和材料数量三列并去重。

**题面或参考口径**　题面未定义“材料量”对应的字段与 NULL 处理；参考 SQL 将其具体化为关联目录表后的非空 catalog_isbn 计数。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　行数不同（预测 788 行，参考 201 行）（仅预测 754 行，仅参考 167 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `instructor_name`、`subject_title`、`COUNT(*)`（788 行 / 去重 788 行 / 含 NULL=否 / 94 ms），参考列 `instructor_name`、`subject_title`、`COUNT(LIBRARY_RESERVE_CATALOG.catalog_isbn) OVER (PARTITION BY LIBRARY_COURSE_INSTRUCTOR.LIBRARY_COURSE_INSTRUCTOR_KEY, LIBRARY_SUBJECT_OFFERED.LIBRARY_SUBJECT_OFFERED_KEY)`（201 行 / 去重 201 行 / 含 NULL=否 / 63 ms）。

原 SQL 仅连接预约明细表、教师表和开设课程表，用 COUNT(*) 将未定义的“材料量”按分配明细行数计数，未关联目录表 library_reserve_catalog 过滤空 ISBN。这使输出行数与计数值偏离参考口径（788 行对比参考 201 行）。

**事后复核结论**　修订版补充连接 library_reserve_catalog，将计数改为 COUNT(c.catalog_isbn)，并把两把分组键的聚合放入 CTE 后在外层对三列输出做 DISTINCT，结果行数由 788 行对齐至与参考一致的 201 行。

### 实库数据验证证据

- 修订查询返回 201 行 / 去重 201 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 原本地逐题审计还做过「材料分配记录与非空 ISBN 的分母」探针，返回 1 行。

### 细粒度错因拆解

- 缺失 library_reserve_catalog 目录表连接
- 将材料数量映射为 COUNT(*) 而非非空 catalog_isbn 计数
- 未区分分组计算键与最终去重投影列的层级

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- 表选择｜预测 `library_course_instructor`、`library_reserve_matrl_detail`、`library_subject_offered` · 参考 `LIBRARY_COURSE_INSTRUCTOR`、`LIBRARY_RESERVE_CATALOG`、`LIBRARY_RESERVE_MATRL_DETAIL`、`LIBRARY_SUBJECT_OFFERED`
- SELECT 输出｜预测 `i.instructor_name`、`s.subject_title`、`COUNT(*)` · 参考 `LIBRARY_COURSE_INSTRUCTOR.instructor_name`、`LIBRARY_SUBJECT_OFFERED.subject_title`、`COUNT(LIBRARY_RESERVE_CATALOG.catalog_isbn) OVER (PARTITION BY LIBRARY_COURSE_INSTRUCTOR.LIBRARY_COURSE_INSTRUCTOR_KEY, LIBRARY_SUBJECT_OFFERED.LIBRARY_SUBJECT_OFFERED_KEY)`
- JOIN 连接｜预测 `JOIN library_course_instructor AS i USING (library_course_instructor_key)`、`JOIN library_subject_offered AS s USING (library_subject_offered_key)` · 参考 `JOIN LIBRARY_RESERVE_MATRL_DETAIL ON LIBRARY_COURSE_INSTRUCTOR.LIBRARY_COURSE_INSTRUCTOR_KEY = LIBRARY_RESERVE_MATRL_DETAIL.LIBRARY_COURSE_INSTRUCTOR_KEY`、`JOIN LIBRARY_SUBJECT_OFFERED ON LIBRARY_SUBJECT_OFFERED.LIBRARY_SUBJECT_OFFERED_KEY = LIBRARY_RESERVE_MATRL_DETAIL.LIBRARY_SUBJECT_OFFERED_KEY`、`JOIN LIBRARY_RESERVE_CATALOG ON LIBRARY_RESERVE_CATALOG.LIBRARY_RESERVE_CATALOG_KEY = LIBRARY_RESERVE_MATRL_DETAIL.LIBRARY_RESERVE_CATALOG_KEY`
- GROUP BY 分组｜预测 `GROUP BY i.library_course_instructor_key, s.library_subject_offered_key, i.instructor_name, s.subject_title` · 参考 无
- 窗口定义｜预测 无 · 参考 `COUNT(LIBRARY_RESERVE_CATALOG.catalog_isbn) OVER (PARTITION BY LIBRARY_COURSE_INSTRUCTOR.LIBRARY_COURSE_INSTRUCTOR_KEY, LIBRARY_SUBJECT_OFFERED.LIBRARY_SUBJECT_OFFERED_KEY)`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
SELECT DISTINCT i.instructor_name,s.subject_title,COUNT(*) FROM library_reserve_matrl_detail r JOIN library_course_instructor i USING(library_course_instructor_key) JOIN library_subject_offered s USING(library_subject_offered_key) GROUP BY i.library_course_instructor_key,s.library_subject_offered_key,i.instructor_name,s.subject_title
```

真实执行共 **788** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    7
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT DISTINCT LIBRARY_COURSE_INSTRUCTOR.instructor_name, LIBRARY_SUBJECT_OFFERED.subject_title, COUNT(LIBRARY_RESERVE_CATALOG.catalog_isbn) OVER (PARTITION BY LIBRARY_COURSE_INSTRUCTOR.LIBRARY_COURSE_INSTRUCTOR_KEY, LIBRARY_SUBJECT_OFFERED.LIBRARY_SUBJECT_OFFERED_KEY) FROM LIBRARY_COURSE_INSTRUCTOR JOIN LIBRARY_RESERVE_MATRL_DETAIL ON LIBRARY_COURSE_INSTRUCTOR.LIBRARY_COURSE_INSTRUCTOR_KEY = LIBRARY_RESERVE_MATRL_DETAIL.LIBRARY_COURSE_INSTRUCTOR_KEY JOIN LIBRARY_SUBJECT_OFFERED ON LIBRARY_SUBJECT_OFFERED.LIBRARY_SUBJECT_OFFERED_KEY = LIBRARY_RESERVE_MATRL_DETAIL.LIBRARY_SUBJECT_OFFERED_KEY JOIN LIBRARY_RESERVE_CATALOG ON LIBRARY_RESERVE_CATALOG.LIBRARY_RESERVE_CATALOG_KEY = LIBRARY_RESERVE_MATRL_DETAIL.LIBRARY_RESERVE_CATALOG_KEY;
```

真实执行共 **201** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2
  ]
]
```

**差异行集合对比（仅预测有 754 行，仅参考有 167 行）**

仅原查询出现的行（样例）

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    8
  ],
  [
    "[文本省略]",
    "[文本省略]",
    5
  ],
  [
    "[文本省略]",
    "[文本省略]",
    8
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    12
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    0
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　每个 instructor key × subject-offered key 算材料数，最后只输出教师名、题名和计数，然后去重。明细表的 822 条可连接记录中有 639 条非空 ISBN。 原查询用了正确的两把分组键，但 COUNT(*) 把题面未定义的‘材料量’解释为分配记录数。对齐标注时连目录表，用 COUNT(catalog_isbn)，再在三列投影上 DISTINCT。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
WITH g AS (SELECT i.instructor_name,s.subject_title,COUNT(c.catalog_isbn) n FROM library_reserve_matrl_detail r JOIN library_course_instructor i USING(library_course_instructor_key) JOIN library_subject_offered s USING(library_subject_offered_key) JOIN library_reserve_catalog c USING(library_reserve_catalog_key) GROUP BY i.library_course_instructor_key,s.library_subject_offered_key,i.instructor_name,s.subject_title) SELECT DISTINCT instructor_name,subject_title,n FROM g
```

真实执行共 **201** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "[文本省略]",
    0
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    1
  ],
  [
    "[文本省略]",
    "[文本省略]",
    2
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
