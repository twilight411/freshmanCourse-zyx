# BEAVER case5 · dw_5181

**第 dw_5181 题** · **dw · 高校数据仓库** · **难度未标注** · **incorrect** · **主因 Schema Linking**

[查看 dw E-R 图](../../erd/beaver-dw.md)

**For each department, provide the department's full name and calculate the range and variance of the total units for subjects offered by that department in the academic year 2024, but only include departments that are degree-granting and exclude the Biology department (Course 7). Do not return any rounded answers.**

**中文题干**　针对每个系，提供系全称并计算该系在 2024 学年开设课程总学分的极差和方差；仅包含授予学位的系并排除生物系（Course 7）。不要对结果四舍五入。

**题目究竟想问啥**　实体为院系与 2024 学年开设课程；筛选授予学位且非 Course 7 的系，排除无有效学分记录的系，按系全称汇总总学分的极差和方差。

**题面或参考口径**　库内同时存在学期快照表 SUBJECT_SUMMARY 与学年目录表 COURSE_CATALOG_SUBJECT_OFFERED，两者在 2024 学年的院系覆盖范围差异显著，参考以学年目录表为准。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`

**执行现象**　行数不同（预测 24 行，参考 35 行）（仅预测 23 行，仅参考 34 行）

✓ 本次 MySQL 实库重跑

**实库重跑详情**　预测列 `department_full_name`、`MAX(s.total_units)-MIN(s.total_units)`、`VARIANCE(s.total_units)`（24 行 / 去重 24 行 / 含 NULL=是 / 0 ms），参考列 `DEPARTMENT_FULL_NAME`、`total_units_range`、`total_units_variance`（35 行 / 去重 35 行 / 含 NULL=否 / 31 ms）。

原 SQL 通过 academic_terms 拼接按学期存储的 subject_summary 统计 2024 学年课程，但该表具有非空学分的系代码仅 26 个，远少于学年目录表的 44 个。叠加筛选条件后原 SQL 只得到 24 个系，遗漏了学年目录中覆盖的其余 11 个系。

**事后复核结论**　修订版改为直接查询含 ACADEMIC_YEAR 字段的 course_catalog_subject_offered 并连接 sis_department，增加 s.total_units IS NOT NULL 过滤并按 department_full_name 分组，返回行数由 24 行变为与参考一致的 35 行。

### 实库数据验证证据

- 修订查询返回 35 行 / 去重 35 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。
- 原本地逐题审计还做过「学年课程目录与跨学期快照的覆盖数」探针，返回 1 行。

### 细粒度错因拆解

- 选错开课数据源（学期快照 subject_summary 覆盖不全，未用 course_catalog_subject_offered）
- 未过滤 total_units 为空的课程记录
- 分组键包含 department_code 与参考仅按 department_full_name 分组不同

### AST 子句级差异清单

<details>
<summary>展开 SQL 子句对照</summary>

- 表选择｜预测 `academic_terms`、`sis_department`、`subject_summary` · 参考 `COURSE_CATALOG_SUBJECT_OFFERED`、`SIS_DEPARTMENT`
- SELECT 输出｜预测 `d.department_full_name`、`MAX(s.total_units) - MIN(s.total_units)`、`VAR_POP(s.total_units)` · 参考 `sd.DEPARTMENT_FULL_NAME`、`MAX(ccso.TOTAL_UNITS) - MIN(ccso.TOTAL_UNITS) AS total_units_range`、`VAR_POP(ccso.TOTAL_UNITS) AS total_units_variance`
- JOIN 连接｜预测 `JOIN academic_terms AS t USING (term_code)`、`JOIN sis_department AS d USING (department_code)` · 参考 `JOIN COURSE_CATALOG_SUBJECT_OFFERED AS ccso ON sd.DEPARTMENT_CODE = ccso.DEPARTMENT_CODE`
- WHERE 条件｜预测 `WHERE t.academic_year = 2024 AND d.is_degree_granting = 'Y' AND d.department_code <> '7'` · 参考 `WHERE ccso.ACADEMIC_YEAR = 2024 AND sd.IS_DEGREE_GRANTING = 'Y' AND sd.DEPARTMENT_CODE <> '7'`
- GROUP BY 分组｜预测 `GROUP BY d.department_code, d.department_full_name` · 参考 `GROUP BY sd.DEPARTMENT_FULL_NAME`
- HAVING 组过滤｜预测 无 · 参考 `HAVING COUNT(ccso.TOTAL_UNITS) > 0`

</details>

## Prediction SQL vs Gold SQL 与真实执行结果对比

BEAVER 的预测栏对应既有审计初稿。样例省略文本字段，差异数量按完整实际结果计算。

### 原始 SQL（Prediction，审计初稿）

```sql
SELECT d.department_full_name,MAX(s.total_units)-MIN(s.total_units),VARIANCE(s.total_units) FROM subject_summary s JOIN academic_terms t USING(term_code) JOIN sis_department d USING(department_code) WHERE t.academic_year=2024 AND d.is_degree_granting='Y' AND d.department_code<>'7' GROUP BY d.department_code,d.department_full_name
```

真实执行共 **24** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    11,
    26.88888888888889
  ],
  [
    "[文本省略]",
    11,
    20.222222222222225
  ],
  [
    "[文本省略]",
    5,
    6.0
  ],
  [
    "[文本省略]",
    0,
    0.0
  ],
  [
    "[文本省略]",
    8,
    9.673469387755103
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT sd.DEPARTMENT_FULL_NAME, MAX(ccso.TOTAL_UNITS) - MIN(ccso.TOTAL_UNITS) AS total_units_range, VARIANCE(ccso.TOTAL_UNITS) AS total_units_variance FROM SIS_DEPARTMENT sd JOIN COURSE_CATALOG_SUBJECT_OFFERED ccso ON sd.DEPARTMENT_CODE = ccso.DEPARTMENT_CODE WHERE ccso.ACADEMIC_YEAR = 2024 AND sd.IS_DEGREE_GRANTING = 'Y' AND sd.DEPARTMENT_CODE <> '7' GROUP BY sd.DEPARTMENT_FULL_NAME HAVING COUNT(ccso.TOTAL_UNITS) > 0
```

真实执行共 **35** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    12,
    30.687499999999996
  ],
  [
    "[文本省略]",
    12,
    19.6875
  ],
  [
    "[文本省略]",
    15,
    21.75524274633726
  ],
  [
    "[文本省略]",
    12,
    23.04
  ],
  [
    "[文本省略]",
    12,
    27.40484429065744
  ]
]
```

**差异行集合对比（仅预测有 23 行，仅参考有 34 行）**

仅原查询出现的行（样例）

```json
[
  [
    "[文本省略]",
    11,
    17.47222222222222
  ],
  [
    "[文本省略]",
    5,
    4.6875
  ],
  [
    "[文本省略]",
    0,
    0.0
  ],
  [
    "[文本省略]",
    11,
    26.159999999999997
  ],
  [
    "[文本省略]",
    8,
    9.673469387755103
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    "[文本省略]",
    12,
    32.0
  ],
  [
    "[文本省略]",
    12,
    25.432098765432094
  ],
  [
    "[文本省略]",
    11,
    9.17333333333333
  ],
  [
    "[文本省略]",
    12,
    21.41
  ],
  [
    "[文本省略]",
    15,
    29.84
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　先数具有非空学分的部门代码。学年课程目录有 44 个，按学期拼 SUBJECT_SUMMARY 仅有 26 个，之后再应用学位和排除 Biology 条件。 我的快照路径得到 24 组。修订用直接存 ACADEMIC_YEAR 的开课目录，再按部门全名统计。

**修订来源**　BEAVER 本地逐题审计的初稿与人工规则化修订 SQL，参考 SQL 独立用于评分。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT d.department_full_name,MAX(s.total_units)-MIN(s.total_units),VARIANCE(s.total_units) FROM course_catalog_subject_offered s JOIN sis_department d USING(department_code) WHERE s.academic_year=2024 AND d.is_degree_granting='Y' AND d.department_code<>'7' AND s.total_units IS NOT NULL GROUP BY d.department_full_name
```

真实执行共 **35** 行，以下为前 5 行以内的样例。

```json
[
  [
    "[文本省略]",
    12,
    30.687499999999996
  ],
  [
    "[文本省略]",
    12,
    19.6875
  ],
  [
    "[文本省略]",
    15,
    21.75524274633726
  ],
  [
    "[文本省略]",
    12,
    23.04
  ],
  [
    "[文本省略]",
    12,
    27.40484429065744
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
