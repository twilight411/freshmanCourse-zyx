# BIRD case34 · D24-1294

**第 1294 题** · **thrombosis_prediction · 血栓临床检验记录** · **moderate** · **incorrect** · **主因 Analytical & Structural**

[查看 thrombosis_prediction E-R 图](../../erd/bird-thrombosis_prediction.svg)

**Please list the patient's ID whose creatinine level is normal and whose anti Cardiolipin antibody concentration level is the highest.**

**中文题干**　请列出肌酐水平正常且抗心磷脂抗体浓度最高的患者 ID。

**题目究竟想问啥**　查询肌酐水平正常（CRE < 1.5）的患者中抗心磷脂抗体浓度（aCL IgA）最高的患者 ID。

未检测到高风险语义歧义模式。

## Text2SQL 错误归因与真实执行核查

**命中错误大类**　`Analytical & Structural`、`Predicate & Filtering`

**执行现象**　行数不同（预测 0 行，参考 1 行）（仅预测 0 行，仅参考 1 行）

✓ 本次 SQLite 实库重跑，附原审阅页错因与模型精析

**实库重跑详情**　预测列 `ID`（0 行 / 去重 0 行 / 含 NULL=否 / 31 ms），参考列 `ID`（1 行 / 去重 1 行 / 含 NULL=否 / 0 ms）。

原 SQL 通过子查询 `SELECT MAX(aCL IgA) FROM Examination` 在全表而非 `CRE < 1.5` 的患者子集内求极值，再与肌酐正常条件取交集。由于全库最高值与正常肌酐子集无交集，预测返回 0 行（参考为 `1567380`）。

**事后复核结论**　固定重跑的修订改为先按 `id` 关联 `Examination` 与 `Laboratory` 并限定 `CRE < 1.5`，再在该子集内对 `aCL IgA` 降序取首条，输出由 0 行变为 1 行（与参考一致）。

### 实库数据验证证据

- 修订查询返回 1 行 / 去重 1 行。修订与参考的输出列数和完整结果集一致，EX 从 0 到 1。

### 细粒度错因拆解

- JOIN 连接键或连接路径与参考不一致
- WHERE 筛选字段不同（模型用 ['acl iga', 'id'] / 参考用 无）
- 聚合目标列不同（预测 ['acl iga'] vs 参考 []）
- 聚合函数不同（预测 ['MAX'] vs 参考 无）
- DISTINCT 去重逻辑不一致（模型多加去重）
- 排序或截断（ORDER BY / LIMIT）不同（预测 LIMIT=None vs 参考 LIMIT=1）
- WHERE/HAVING 数值阈值不同（模型 ['1.5', '1.5'] vs 参考 ['1.5']）
- 筛选比较运算符不同（预测 ['EQ', 'In', 'LT'] vs 参考 ['LT']）

### AST 子句级差异清单

- `JOIN ON：预测 [] vs 参考 [(('examination', 'id'), ('laboratory', 'id'))]`
- `WHERE 列：模型独有 ['acl iga', 'id']；参考独有 []`
- `聚合函数：预测 ['MAX'] vs 参考 []`
- `DISTINCT：预测=True vs 参考=False`
- `ORDER/LIMIT：预测 LIMIT=None vs 参考 LIMIT=1`
- `WHERE 数值：模型 ['1.5', '1.5'] vs 参考 ['1.5']`
- `WHERE 运算符：预测 ['EQ', 'In', 'LT'] vs 参考 ['LT']`

## Prediction SQL vs Gold SQL 与真实执行结果对比

### 模型预测 SQL（Prediction）

```sql
SELECT DISTINCT E.ID
FROM Examination E
WHERE E.`aCL IgA` = (SELECT MAX(`aCL IgA`) FROM Examination)
  AND E.ID IN (
      SELECT L.ID
      FROM Laboratory L
      WHERE L.CRE < 1.5
  );
```

真实执行共 **0** 行，以下为前 5 行以内的样例。

```json
[]
```

### 参考答案 SQL（Gold）

```sql
SELECT T2.ID FROM Laboratory AS T1 INNER JOIN Examination AS T2 ON T1.ID = T2.ID WHERE T1.CRE < 1.5 ORDER BY T2.`aCL IgA` DESC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    1567380
  ]
]
```

**差异行集合对比（仅预测有 0 行，仅参考有 1 行）**

仅原查询出现的行（样例）

```json
[]
```

仅参考答案出现的行（样例）

```json
[
  [
    1567380
  ]
]
```

## 修订 SQL 与复跑结果

**调整做法**　只在 CRE 小于 1.5 的患者中对 aCL IgA 降序取首项，避免把全库极值套到子集上。

**修订来源**　本次根据审阅页错因补写的 SQL，数据库已复核。中文复盘由 agy 协助整理，SQL 与结果以本机数据库复跑为准。

### 调整后 SQL

```sql
SELECT e.ID FROM Examination e WHERE EXISTS(SELECT 1 FROM Laboratory l WHERE l.ID=e.ID AND l.CRE<1.5) ORDER BY e.`aCL IgA` DESC LIMIT 1
```

真实执行共 **1** 行，以下为前 5 行以内的样例。

```json
[
  [
    1567380
  ]
]
```

[前端配置](frontend.json) · [后端 SQL](backend.json) · [本次实跑记录](result.json)
