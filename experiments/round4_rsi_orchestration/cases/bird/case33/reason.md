# BIRD case33 · D24-1264

**用 APS 诊断映射题目的患者集合**

在 Patient 用 Diagnosis=APS 识别患者。再核对 Laboratory.C4，按患者 ID 去重计数。

## 原题与错误来源

> Among the patients have blood clots in veins, how many of them have a normal level of complement 4?

审阅页轮次 full_sqlite_deepseek，原题编号 #1264，数据库 thrombosis_prediction。错题的题意歧义列表为空。

审阅页归类为 Schema Linking。模型忽略了 Evidence 中“APS will result in Blood Clots in veins”的映射提示，误选 Examination 表的 `Thrombosis = 1` 而非 Patient 表的 `Diagnosis = 'APS'`，导致预测返回 0（参考 1）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 1 | 1 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 的行数与参考相同，差异在返回值或类型。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
