# BIRD case33 · D24-1264

**第 1264 题** · **thrombosis_prediction · 血栓临床检验记录** · **moderate** · **incorrect** · **主因 Schema Linking**

[查看 thrombosis_prediction E-R 图](../../erd/bird-thrombosis_prediction.svg)

**Among the patients have blood clots in veins, how many of them have a normal level of complement 4?**

**中文题干**　在患有静脉血栓的患者中，有多少人的补体 4 水平正常？

**题目究竟想问啥**　统计诊断为 APS（抗磷脂综合征，对应静脉血栓）且补体 4 水平正常（C4 > 10）的去重患者人数。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Schema Linking`、`Predicate & Filtering`

**执行现象**　行数同为 1，返回值或类型不同（仅预测 1 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `COUNT(DISTINCT e.ID)`（1 行 / 去重 1 行 / 含 NULL=否 / 16 ms），参考列 `COUNT(DISTINCT T1.ID)`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 忽略了 Evidence 中“APS will result in Blood Clots in veins”的映射提示，漏选 `Patient` 表而误用 `Examination` 表的 `Thrombosis = 1` 筛选患者。表与过滤条件同时偏离 `Patient.Diagnosis = 'APS'`，导致统计结果返回 0（参考为 1）。

**事后复核结论**　固定重跑的修订改为在 `Patient` 表中以 `Diagnosis = 'APS'` 识别患者，再按 `id` 关联 `Laboratory` 核对 `C4 > 10` 并按患者 ID 去重计数，返回 1 行统计结果。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- 表选择不同：模型漏选 ['patient']，多选 ['examination']
- JOIN 连接键或连接路径与参考不一致
- WHERE 筛选字段不同（模型用 ['id', 'thrombosis'] / 参考用 ['diagnosis']）
- WHERE 文本筛选值不同（模型 [] vs 参考 ['APS']）
- WHERE/HAVING 数值阈值不同（模型 ['1', '1', '10', '10'] vs 参考 ['10']）

### AST 子句级差异清单

- `FROM/JOIN 表：表选择不同：模型漏选 ['patient']，多选 ['examination']`
- `JOIN ON：预测 [] vs 参考 [(('laboratory', 'id'), ('patient', 'id'))]`
- `WHERE 列：模型独有 ['id', 'thrombosis']；参考独有 ['diagnosis']`
- `WHERE 文本值：模型 [] vs 参考 ['APS']`
- `WHERE 数值：模型 ['1', '1', '10', '10'] vs 参考 ['10']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT COUNT(DISTINCT e.ID)
FROM Examination e
WHERE e.Thrombosis = 1
  AND EXISTS (
      SELECT 1
      FROM Laboratory l
      WHERE l.ID = e.ID
        AND l.C4 > 10
  );
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    0
  ]
]
```

### 参考答案 SQL（Gold）

```sql
SELECT COUNT(DISTINCT T1.ID) FROM Patient AS T1 INNER JOIN Laboratory AS T2 ON T1.ID = T2.ID WHERE T2.C4 > 10 AND T1.Diagnosis = 'APS'
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    1
  ]
]
```

**差异行集合对比（仅预测有 1 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[
  [
    0
  ]
]
```

仅参考答案出现的行（样例）

```json
[
  [
    1
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　在 Patient 用 Diagnosis=APS 识别患者。再核对 Laboratory.C4，按患者 ID 去重计数。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT COUNT(DISTINCT p.ID) FROM Patient p WHERE p.Diagnosis='APS' AND EXISTS(SELECT 1 FROM Laboratory l WHERE l.ID=p.ID AND l.C4>10)
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    1
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
