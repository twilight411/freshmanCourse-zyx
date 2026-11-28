# BIRD case34 · D24-1294

**先限定 CRE 再取抗体极值**

只在 CRE 小于 1.5 的患者中对 aCL IgA 降序取首项，避免把全库极值套到子集上。

## 原题与错误来源

> Please list the patient's ID whose creatinine level is normal and whose anti Cardiolipin antibody concentration level is the highest.

审阅页轮次 full_sqlite_deepseek，原题编号 #1294，数据库 thrombosis_prediction。错题的题意歧义列表为空。

审阅页归类为 Analytical & Structural。子查询 SELECT MAX(`aCL IgA`) FROM Examination 在全表而非“CRE < 1.5 的患者子集”内求最大值，导致先取全库最高 aCL IgA 后再与 CRE < 1.5 求交集为空，预测返回 0 行（参考为 1567380）。

修订来源为本次根据审阅页错因补写的 SQL，数据库已复核。

## 实际运行结果

| SQL | 返回行数 | 不同元组 | 输出列数 | EX |
| --- | ---: | ---: | ---: | ---: |
| 原 SQL | 0 | 0 | 1 | 0 |
| 修订 SQL | 1 | 1 | 1 | 1 |
| 参考 SQL | 1 | 1 | 1 | 参考 |

修订后的输出列数与参考一致，完整结果集一致。原 SQL 返回 0 行，参考返回 1 行。

[前端配置](frontend.json) · [后端 SQL](backend.json) · [实跑记录](result.json)
