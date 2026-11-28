# BEAVER case4 · dw_19

**第 dw_19 题** · **dw · 高校数据仓库** · **难度未标注** · **incorrect** · **主因 Schema Linking**

[查看 dw E-R 图](../../erd/beaver-dw.md)

**For each department, list the department name, the average, range, and variance of the total units for subjects offered in the 2022 academic year that are degree granting and have at least one subject with more than 9 total units, but only include departments that are not 'Mathematics' (Course 18). Do not return any rounded answers.**

**中文题干**　针对每个系，列出系名以及 2022 学年开设课程总学分的均值、极差和方差；仅包含授予学位、至少有一门课程总学分超过 9 且非数学系（Course 18）的系。不要对结果四舍五入。

**题目究竟想问啥**　实体为院系及 2022 学年开设课程；以授予学位、排除 Course 18 且系内存在总学分 > 9 课程作为系级筛选资格，在不剔除其余课程的前提下对该系完整课程群计算总学分的均值、极差和方差。

**题面或参考口径**　2022 学年开课存在学期汇总表与学年目录表两套路径，且参考 SQL 连接 SIS_SUBJECT_CODE 后带入的重复行会直接参与统计。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　行数不同（预测 25 行，参考 24 行）（仅预测 25 行，仅参考 24 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `department_name`、`AVG(s.total_units)`、`MAX(s.total_units)-MIN(s.total_units)`、`VARIANCE(s.total_units)`（25 行 / 去重 25 行 / 含 NULL=否 / 0 ms），参考列 `DEPARTMENT_NAME`、`avg_total_units`、`total_units_range`、`total_units_variance`（24 行 / 去重 24 行 / 含 NULL=否 / 47 ms）。

原 SQL 虽正确使用 HAVING MAX(s.total_units) > 9 保留了系内完整课程群，但将 2022 学年开课映射到按学期关联的 subject_summary 与 sis_department。该表路径与参考所用的课程目录三表路径覆盖不同，导致返回 25 个系而非参考的 24 个系。

**事后复核结论**　修订版改用 sis_course_description、sis_subject_code 与 course_catalog_subject_offered 三表连接，补齐 department_name <> 'Mathematics' 与 department <> '18' 过滤并保留 HAVING MAX(total_units) > 9，结果由 25 行对齐至与参考一致的 24 行。

### 实库数据验证证据

- 修订查询返回 24 行 / 去重 24 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 开课数据源选择偏差（学期汇总表 subject_summary vs 学年目录三表路径）
- 未同时在系名与系代码上排除 Mathematics / 18
- 分组键多含 department_code 而参考按 department_name 分组

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- 表选择｜预测 `academic_terms`、`sis_department`、`subject_summary` · 参考 `COURSE_CATALOG_SUBJECT_OFFERED`、`SIS_COURSE_DESCRIPTION`、`SIS_SUBJECT_CODE`
- SELECT 输出｜预测 `d.department_name`、`AVG(s.total_units)`、`MAX(s.total_units) - MIN(s.total_units)`、`VAR_POP(s.total_units)` · 参考 `ic.DEPARTMENT_NAME`、`AVG(ic.TOTAL_UNITS) AS avg_total_units`、`MAX(ic.TOTAL_UNITS) - MIN(ic.TOTAL_UNITS) AS total_units_range`、`VAR_POP(ic.TOTAL_UNITS) AS total_units_variance`
- JOIN 连接｜预测 `JOIN academic_terms AS t USING (term_code)`、`JOIN sis_department AS d USING (department_code)` · 参考 `JOIN (SELECT DEPARTMENT_NAME FROM inner_cte WHERE TOTAL_UNITS > 9 GROUP BY DEPARTMENT_NAME) AS dept_with_high_unit ON ic.DEPARTMENT_NAME = dept_with_high_unit.DEPARTMENT_NAME`、`JOIN SIS_COURSE_DESCRIPTION ON SIS_SUBJECT_CODE.COURSE_NUMBER = SIS_COURSE_DESCRIPTION.COURSE`、`JOIN COURSE_CATALOG_SUBJECT_OFFERED ON SIS_COURSE_DESCRIPTION.COURSE = COURSE_CATALOG_SUBJECT_OFFERED.SUBJECT_CODE`
- WHERE 条件｜预测 `WHERE t.academic_year = 2022 AND d.is_degree_granting = 'Y' AND d.department_code <> '18'` · 参考 `WHERE TOTAL_UNITS > 9`、`WHERE COURSE_CATALOG_SUBJECT_OFFERED.ACADEMIC_YEAR = 2022 AND SIS_COURSE_DESCRIPTION.IS_DEGREE_GRANTING = 'Y' AND SIS_COURSE_DESCRIPTION.DEPARTMENT_NAME <> 'Mathematics' AND SIS_COURSE_DESCRIPTION.DEPARTMENT <> '18'`
- GROUP BY 分组｜预测 `GROUP BY d.department_code, d.department_name` · 参考 `GROUP BY ic.DEPARTMENT_NAME`、`GROUP BY DEPARTMENT_NAME`
- HAVING 组过滤｜预测 `HAVING MAX(s.total_units) > 9` · 参考 无
- ORDER BY 顺序｜预测 无 · 参考 `ORDER BY total_units_range DESC`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
SELECT d.department_name,AVG(s.total_units),MAX(s.total_units)-MIN(s.total_units),VARIANCE(s.total_units) FROM subject_summary s JOIN academic_terms t USING(term_code) JOIN sis_department d USING(department_code) WHERE t.academic_year=2022 AND d.is_degree_granting='Y' AND d.department_code<>'18' GROUP BY d.department_code,d.department_name HAVING MAX(s.total_units)>9
```

真实执行共 **25** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "6.5000",
    11,
    30.25
  ],
  [
    "[文本省略]",
    "6.1875",
    11,
    14.777343749999998
  ],
  [
    "[文本省略]",
    "12.0000",
    0,
    0.0
  ],
  [
    "[文本省略]",
    "9.5714",
    11,
    16.53061224489796
  ],
  [
    "[文本省略]",
    "7.0000",
    9,
    14.0
  ]
]
```

### 参考答案 SQL（Gold）

```sql
WITH inner_cte AS ( SELECT SIS_COURSE_DESCRIPTION.DEPARTMENT_NAME, COURSE_CATALOG_SUBJECT_OFFERED.TOTAL_UNITS FROM SIS_SUBJECT_CODE JOIN SIS_COURSE_DESCRIPTION ON SIS_SUBJECT_CODE.COURSE_NUMBER = SIS_COURSE_DESCRIPTION.COURSE JOIN COURSE_CATALOG_SUBJECT_OFFERED ON SIS_COURSE_DESCRIPTION.COURSE = COURSE_CATALOG_SUBJECT_OFFERED.SUBJECT_CODE WHERE COURSE_CATALOG_SUBJECT_OFFERED.ACADEMIC_YEAR = 2022 AND SIS_COURSE_DESCRIPTION.IS_DEGREE_GRANTING = 'Y' AND SIS_COURSE_DESCRIPTION.DEPARTMENT_NAME <> 'Mathematics' AND SIS_COURSE_DESCRIPTION.DEPARTMENT <> '18' ) SELECT ic.DEPARTMENT_NAME, AVG(ic.TOTAL_UNITS) AS avg_total_units, MAX(ic.TOTAL_UNITS) - MIN(ic.TOTAL_UNITS) AS total_units_range, VARIANCE(ic.TOTAL_UNITS) AS total_units_variance FROM inner_cte ic JOIN ( SELECT DEPARTMENT_NAME FROM inner_cte WHERE TOTAL_UNITS > 9 GROUP BY DEPARTMENT_NAME ) dept_with_high_unit ON ic.DEPARTMENT_NAME = dept_with_high_unit.DEPARTMENT_NAME GROUP BY ic.DEPARTMENT_NAME ORDER BY total_units_range DESC;
```

真实执行共 **24** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "5.0000",
    18,
    37.142857142857146
  ],
  [
    "[文本省略]",
    "7.8679",
    15,
    20.114631541473837
  ],
  [
    "[文本省略]",
    "6.9500",
    15,
    14.747499999999997
  ],
  [
    "[文本省略]",
    "10.3636",
    15,
    18.59504132231405
  ],
  [
    "[文本省略]",
    "4.7273",
    15,
    37.47107438016529
  ]
]
```

**差异行集合对比（仅预测有 25 行，仅参考有 24 行）**

仅原查询出现的行（样例）

```json
[
  [
    "[文本省略]",
    "12.0000",
    0,
    0.0
  ],
  [
    "[文本省略]",
    "8.0000",
    6,
    8.0
  ],
  [
    "[文本省略]",
    "6.5000",
    11,
    30.25
  ],
  [
    "[文本省略]",
    "8.0000",
    17,
    53.5
  ],
  [
    "[文本省略]",
    "10.5000",
    3,
    2.25
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "[文本省略]",
    "6.8333",
    12,
    24.805555555555557
  ],
  [
    "[文本省略]",
    "12.0000",
    0,
    0.0
  ],
  [
    "[文本省略]",
    "5.0000",
    18,
    37.142857142857146
  ],
  [
    "[文本省略]",
    "4.7273",
    15,
    37.47107438016529
  ],
  [
    "[文本省略]",
    "7.4000",
    12,
    27.439999999999998
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　用 HAVING MAX(total_units)>9 筛部门。若把条件放入 WHERE total_units>9，均值、极差和方差的输入同时被改写。 初答把课程快照映射到按学期关联的 SUBJECT_SUMMARY，结果有 25 组。修订对齐标注的三张目录表和 COURSE/SUBJECT_CODE 关系，并保留组内完整学分。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
WITH x AS (SELECT d.department_name,c.total_units FROM sis_course_description d JOIN sis_subject_code s ON s.course_number=d.course JOIN course_catalog_subject_offered c ON c.subject_code=d.course WHERE c.academic_year=2022 AND d.is_degree_granting='Y' AND d.department_name<>'Mathematics' AND d.department<>'18') SELECT department_name,AVG(total_units),MAX(total_units)-MIN(total_units),VARIANCE(total_units) FROM x GROUP BY department_name HAVING MAX(total_units)>9
```

真实执行共 **24** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    "7.4000",
    12,
    27.439999999999998
  ],
  [
    "[文本省略]",
    "4.1667",
    12,
    24.972222222222218
  ],
  [
    "[文本省略]",
    "10.5500",
    13,
    7.847500000000001
  ],
  [
    "[文本省略]",
    "8.4000",
    12,
    23.04
  ],
  [
    "[文本省略]",
    "7.2000",
    12,
    20.16
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
