# BIRD 与 BEAVER 工作流验收案例

BIRD 36 题、BEAVER 10 题，共用 [RSI 案例工作流页面](http://127.0.0.1:3001/case-workflows)。在页面选择数据集和案例，再点「运行此案例」。N1–N6 展示题意、表绑定、调整理由、SQL 校验、只读执行和结果比对。浏览器经 Next.js 将保存的编排连线传给本地 Python 工作流服务，由服务从对应后端 JSON 读取三条 SQL 并现场执行。

每题目录都使用同一个编号。frontend.json 是页面实际读取的调整后编排，backend.json 是服务实际读取的确定版 SQL 与节点配置，result.json 由本次数据库查询生成，reason.md 说明调整原因与结果。运行结果记录三路行数、不同元组数、少量样本、结果集摘要和时间。BEAVER 的文本样本做了省略，比较使用完整的实际返回值。

BIRD 选择审阅页 bird_taxonomy_review.html 中完整 Dev 2024 SQLite 的 DeepSeek Flash 思考 high 轮次（full_sqlite_deepseek），按页面条件“结果错误”和“无歧义”得到 36 题。4 题沿用审阅页人工 SQL，另外 32 题按审阅页错因补写修订，并逐题使用 SQLite 与参考 SQL 比对。BEAVER 选取本地逐题审计里已有的初稿与修订 SQL，覆盖 DW Real、DW、Neutron 和 Nova。此次验收是固定 SQL 的本地数据库重跑，反映这 46 道已选案例的修订效果。BIRD 使用 SQLite 精确结果集，BEAVER 使用原本地审计的 MySQL 口径，保留 SQL NULL，其他值按去空格字符串比较。两者都忽略行顺序和重复行，要求输出列数一致。

## 本地启动

1. 启动现有 RSI Next.js 前端开发服务。独立工作区需将本轮 rsi-data-platform/app/case-workflows 和 next.config.ts 中的 rsi-case-api 开发代理合入完整前端。
2. 准备本地 BIRD Dev 2024 SQLite 目录，其子目录含各库的 .sqlite 文件。BEAVER 使用已有 MySQL 快照，端口默认 33306，需能查询 dw、neutron 和 nova。
3. 在本轮目录打开 PowerShell，使用已安装 sqlglot 和 mysql-connector-python 的 Python。MySQL 凭证从本地环境变量 RSI_CASE_MYSQL_PASSWORD 读取，也可通过 --mysql-password-file 指向已有的本地凭证文件。数据库和凭证保留在本机。

```powershell
$BirdDevDatabases = Read-Host '输入本机 dev_databases 目录'
python ./services/rsi-memory-agent/case_workflows.py --bird-db-root $BirdDevDatabases --mysql-port 33306
```

MySQL 用户默认为 root，可通过 --mysql-user 使用已有的只读账号。前端使用端口 3001，Python 工作流使用 8790。安装 Playwright 后，可用下面的命令逐题点击并核对响应、页面 EX 和落盘文件。

```powershell
python ./scripts/verify_case_workflows.py --base-url http://127.0.0.1:3001
```

## BIRD 的 36 题

| 编号 | 原始题号 | 调整内容 | 前端 | 后端 | 实跑 | 原因 |
| --- | --- | --- | --- | --- | --- | --- |
| case1 | D24-0001 | 资助比例与学校类型的字段绑定 | [JSON](bird/case1/frontend.json) | [JSON](bird/case1/backend.json) | [0 → 1](bird/case1/result.json) | [说明](bird/case1/reason.md) |
| case2 | D24-0022 | 排除汇总层级的空学校名 | [JSON](bird/case2/frontend.json) | [JSON](bird/case2/backend.json) | [0 → 1](bird/case2/result.json) | [说明](bird/case2/reason.md) |
| case3 | D24-0070 | 使用学校组织类别代码 | [JSON](bird/case3/frontend.json) | [JSON](bird/case3/backend.json) | [0 → 1](bird/case3/result.json) | [说明](bird/case3/reason.md) |
| case4 | D24-0075 | 从学校表取学段和校名 | [JSON](bird/case4/frontend.json) | [JSON](bird/case4/backend.json) | [0 → 1](bird/case4/result.json) | [说明](bird/case4/reason.md) |
| case5 | D24-0077 | 学校年级范围与资格比例分开绑定 | [JSON](bird/case5/frontend.json) | [JSON](bird/case5/backend.json) | [0 → 1](bird/case5/result.json) | [说明](bird/case5/reason.md) |
| case6 | D24-0089 | 使用实库存储的地区大小写 | [JSON](bird/case6/frontend.json) | [JSON](bird/case6/backend.json) | [0 → 1](bird/case6/result.json) | [说明](bird/case6/reason.md) |
| case7 | D24-0093 | 地区筛选值用库内大小写 | [JSON](bird/case7/frontend.json) | [JSON](bird/case7/backend.json) | [0 → 1](bird/case7/result.json) | [说明](bird/case7/reason.md) |
| case8 | D24-0137 | 运行中合同包含两种状态 | [JSON](bird/case8/frontend.json) | [JSON](bird/case8/backend.json) | [0 → 1](bird/case8/result.json) | [说明](bird/case8/reason.md) |
| case9 | D24-0173 | 账户频率与订单用途分别取证 | [JSON](bird/case9/frontend.json) | [JSON](bird/case9/backend.json) | [0 → 1](bird/case9/result.json) | [说明](bird/case9/reason.md) |
| case10 | D24-0190 | 地区大小写与年份条件独立保留 | [JSON](bird/case10/frontend.json) | [JSON](bird/case10/backend.json) | [0 → 1](bird/case10/result.json) | [说明](bird/case10/reason.md) |
| case11 | D24-0192 | 扩充贷款平均值的运行状态集合 | [JSON](bird/case11/frontend.json) | [JSON](bird/case11/backend.json) | [0 → 1](bird/case11/result.json) | [说明](bird/case11/reason.md) |
| case12 | D24-0223 | 将键的两端归到一个输出列 | [JSON](bird/case12/frontend.json) | [JSON](bird/case12/backend.json) | [0 → 1](bird/case12/result.json) | [说明](bird/case12/reason.md) |
| case13 | D24-0227 | 按数值类型保留三位小数 | [JSON](bird/case13/frontend.json) | [JSON](bird/case13/backend.json) | [0 → 1](bird/case13/result.json) | [说明](bird/case13/reason.md) |
| case14 | D24-0245 | 分子和分母使用同一连接粒度 | [JSON](bird/case14/frontend.json) | [JSON](bird/case14/backend.json) | [0 → 1](bird/case14/result.json) | [说明](bird/case14/reason.md) |
| case15 | D24-0255 | 有效分子内的单键比例 | [JSON](bird/case15/frontend.json) | [JSON](bird/case15/backend.json) | [0 → 1](bird/case15/result.json) | [说明](bird/case15/reason.md) |
| case16 | D24-0357 | 排除缺失的促销类型 | [JSON](bird/case16/frontend.json) | [JSON](bird/case16/backend.json) | [0 → 1](bird/case16/result.json) | [说明](bird/case16/reason.md) |
| case17 | D24-0359 | 排除缺失的原始卡牌类型 | [JSON](bird/case17/frontend.json) | [JSON](bird/case17/backend.json) | [0 → 1](bird/case17/result.json) | [说明](bird/case17/reason.md) |
| case18 | D24-0392 | 按卡牌名去重后再取前三 | [JSON](bird/case18/frontend.json) | [JSON](bird/case18/backend.json) | [0 → 1](bird/case18/result.json) | [说明](bird/case18/reason.md) |
| case19 | D24-0393 | 对两项同时非空条件取反 | [JSON](bird/case19/frontend.json) | [JSON](bird/case19/backend.json) | [0 → 1](bird/case19/result.json) | [说明](bird/case19/reason.md) |
| case20 | D24-0430 | 用套牌翻译并返回套牌名与编号 | [JSON](bird/case20/frontend.json) | [JSON](bird/case20/backend.json) | [0 → 1](bird/case20/result.json) | [说明](bird/case20/reason.md) |
| case21 | D24-0431 | 修正海外发行条件与套牌语言来源 | [JSON](bird/case21/frontend.json) | [JSON](bird/case21/backend.json) | [0 → 1](bird/case21/result.json) | [说明](bird/case21/reason.md) |
| case22 | D24-0500 | 去掉空日文译名 | [JSON](bird/case22/frontend.json) | [JSON](bird/case22/backend.json) | [0 → 1](bird/case22/result.json) | [说明](bird/case22/reason.md) |
| case23 | D24-0653 | 从用户表查展示名 | [JSON](bird/case23/frontend.json) | [JSON](bird/case23/backend.json) | [0 → 1](bird/case23/result.json) | [说明](bird/case23/reason.md) |
| case24 | D24-0698 | 以单行两列返回评论数与回答数 | [JSON](bird/case24/frontend.json) | [JSON](bird/case24/backend.json) | [0 → 1](bird/case24/result.json) | [说明](bird/case24/reason.md) |
| case25 | D24-0866 | 恢复车手姓名的两个输出列 | [JSON](bird/case25/frontend.json) | [JSON](bird/case25/backend.json) | [0 → 1](bird/case25/result.json) | [说明](bird/case25/reason.md) |
| case26 | D24-0887 | 跨赛季用赛事名匹配 | [JSON](bird/case26/frontend.json) | [JSON](bird/case26/backend.json) | [0 → 1](bird/case26/result.json) | [说明](bird/case26/reason.md) |
| case27 | D24-1022 | 排除最小潜力排序中的空值 | [JSON](bird/case27/frontend.json) | [JSON](bird/case27/backend.json) | [0 → 1](bird/case27/result.json) | [说明](bird/case27/reason.md) |
| case28 | D24-1036 | 比较阈值限定在 2012 年总体 | [JSON](bird/case28/frontend.json) | [JSON](bird/case28/backend.json) | [0 → 1](bird/case28/result.json) | [说明](bird/case28/reason.md) |
| case29 | D24-1142 | 使用完整的意大利联赛名 | [JSON](bird/case29/frontend.json) | [JSON](bird/case29/backend.json) | [0 → 1](bird/case29/result.json) | [说明](bird/case29/reason.md) |
| case30 | D24-1143 | 使用完整的荷兰联赛名 | [JSON](bird/case30/frontend.json) | [JSON](bird/case30/backend.json) | [0 → 1](bird/case30/result.json) | [说明](bird/case30/reason.md) |
| case31 | D24-1178 | 排除缺失的首次就诊日期 | [JSON](bird/case31/frontend.json) | [JSON](bird/case31/backend.json) | [0 → 1](bird/case31/result.json) | [说明](bird/case31/reason.md) |
| case32 | D24-1196 | 按有效症状值计算频次 | [JSON](bird/case32/frontend.json) | [JSON](bird/case32/backend.json) | [0 → 1](bird/case32/result.json) | [说明](bird/case32/reason.md) |
| case33 | D24-1264 | 用 APS 诊断映射题目的患者集合 | [JSON](bird/case33/frontend.json) | [JSON](bird/case33/backend.json) | [0 → 1](bird/case33/result.json) | [说明](bird/case33/reason.md) |
| case34 | D24-1294 | 先限定 CRE 再取抗体极值 | [JSON](bird/case34/frontend.json) | [JSON](bird/case34/backend.json) | [0 → 1](bird/case34/result.json) | [说明](bird/case34/reason.md) |
| case35 | D24-1314 | 专业部门使用完整枚举名 | [JSON](bird/case35/frontend.json) | [JSON](bird/case35/backend.json) | [0 → 1](bird/case35/result.json) | [说明](bird/case35/reason.md) |
| case36 | D24-1464 | 统一日期格式并保留已出席成员 | [JSON](bird/case36/frontend.json) | [JSON](bird/case36/backend.json) | [0 → 1](bird/case36/result.json) | [说明](bird/case36/reason.md) |

## BIRD 逐题复盘总结

以下 10 点来自对这批错题的人工归纳。

1. 列出某个字段时，默认该字段不包括空。 [D24-0357](bird/case16/reason.md)、[D24-0359](bird/case17/reason.md)、[D24-0500](bird/case22/reason.md)

2. 非空字段返回空了，那就得重新审视所有可能的候选字段了。 [D24-0075](bird/case4/reason.md)、[D24-0653](bird/case23/reason.md)

3. 列出套牌（不知道实际含义是名称）。Please list top two sets of cards with their IDs that have Italian-language cards and are located in the Shadowmoor block in alphabetical order.

   中文题干：请按字母顺序列出包含意大利语卡牌且位于 Shadowmoor 系列块中的前两个套牌及其 ID。多意图不会正确理解。 [D24-0430](bird/case20/reason.md)

4. EVIDENCE 的否定不会写。 [D24-0393](bird/case19/reason.md)

5. LEFT JOIN 和 INNER JOIN 不会用。 [D24-0245](bird/case14/reason.md)、[D24-0255](bird/case15/reason.md)

6. 特定知识（双向链接）。 [D24-0223](bird/case12/reason.md)

7. 输出数字的时候跑去用 printf 了而没再转为数值类型。 [D24-0227](bird/case13/reason.md)、[D24-0255](bird/case15/reason.md)

8. 正确的多指标写法也应该是「横向子查询」。 [D24-0698](bird/case24/reason.md)

9. 意大利甲级联赛和意大利且甲级联赛的区别。 [D24-1142](bird/case29/reason.md)、[D24-1143](bird/case30/reason.md)

10. 某个事件 A 有最多的特点 B 的内容是 NULL，因为没过滤没填特点的。比如考生最多的学校，系统性红斑狼疮的最多症状。 [D24-0022](bird/case2/reason.md)、[D24-1196](bird/case32/reason.md)

补充核查。空值处理取决于题意和输出口径。套牌题的英文要求字母顺序，参考 SQL 用 ID 排序，按名称的实跑见该题说明。同一行的两个指标也可以直接来自同一条记录，评论数与回答数的案例就是这样。

## BEAVER 的 10 题

| 编号 | 原始题号 | 调整内容 | 前端 | 后端 | 实跑 | 原因 |
| --- | --- | --- | --- | --- | --- | --- |
| case1 | dw_real_2 | 分组键可以参与计算而不进入输出 | [JSON](beaver/case1/frontend.json) | [JSON](beaver/case1/backend.json) | [0 → 1](beaver/case1/result.json) | [说明](beaver/case1/reason.md) |
| case2 | dw_real_24 | 同为 797 行时，会话数仍可因分组层级而不同 | [JSON](beaver/case2/frontend.json) | [JSON](beaver/case2/backend.json) | [0 → 1](beaver/case2/result.json) | [说明](beaver/case2/reason.md) |
| case3 | dw_real_116 | 楼高、可见楼层数和楼层跨度会选出不同楼 | [JSON](beaver/case3/frontend.json) | [JSON](beaver/case3/backend.json) | [0 → 1](beaver/case3/result.json) | [说明](beaver/case3/reason.md) |
| case4 | dw_19 | 超过 9 学分是部门资格，均值使用完整课程群 | [JSON](beaver/case4/frontend.json) | [JSON](beaver/case4/backend.json) | [0 → 1](beaver/case4/result.json) | [说明](beaver/case4/reason.md) |
| case5 | dw_5181 | 学年目录与学期快照的覆盖不同 | [JSON](beaver/case5/frontend.json) | [JSON](beaver/case5/backend.json) | [0 → 1](beaver/case5/result.json) | [说明](beaver/case5/reason.md) |
| case6 | neutron_258 | 先编号还是先过滤，可用同一条记录识别 | [JSON](beaver/case6/frontend.json) | [JSON](beaver/case6/backend.json) | [0 → 1](beaver/case6/result.json) | [说明](beaver/case6/reason.md) |
| case7 | neutron_480 | 有路由是资格，连接路由会重复计地址池 | [JSON](beaver/case7/frontend.json) | [JSON](beaver/case7/backend.json) | [0 → 1](beaver/case7/result.json) | [说明](beaver/case7/reason.md) |
| case8 | neutron_550 | 同 MTU 的 peer 组会改变 running sum | [JSON](beaver/case8/frontend.json) | [JSON](beaver/case8/backend.json) | [0 → 1](beaver/case8/result.json) | [说明](beaver/case8/reason.md) |
| case9 | nova_395 | 状态总计要跨状态把用户再次去重 | [JSON](beaver/case9/frontend.json) | [JSON](beaver/case9/backend.json) | [0 → 1](beaver/case9/result.json) | [说明](beaver/case9/reason.md) |
| case10 | nova_240 | 空 JSON 数组的文本表示有两个字符 | [JSON](beaver/case10/frontend.json) | [JSON](beaver/case10/backend.json) | [0 → 1](beaver/case10/result.json) | [说明](beaver/case10/reason.md) |

## BEAVER 逐题复盘总结

以下 10 点基于本地逐题审计与三路 SQL 的实库对照。

1. **区分学年目录表与学期快照表的覆盖范围**　在数据仓库中，按学期汇总的快照表（如 subject_summary）与直接按学年记录的课程目录表（如 course_catalog_subject_offered）在部门和课程覆盖上存在显著差异，按学年统计前应先核对不同表族的实体覆盖。 [dw_19](beaver/case4/reason.md)、[dw_5181](beaver/case5/reason.md)

2. **将抽象业务量词映射到具体列并核查 NULL 影响**　面对“材料量”“最多楼层”等抽象措辞，不能凭直觉套用 COUNT(*) 或单一房间表计数，需结合关联目录/维度表的具体字段（如非空 catalog_isbn 或 LEVEL_ID 跨度）确认指标定义与 NULL 过滤语义。 [dw_real_2](beaver/case1/reason.md)、[dw_real_116](beaver/case3/reason.md)

3. **资格条件优先用 EXISTS 或 HAVING 防止连接膨胀**　当题面要求“至少有一条路由”“至少有一条元数据”或“至少有一门课超过 9 学分”时，这类条件本质是实体资格而非展开维度，直接多表 JOIN 容易放大行数并扭曲 COUNT、SUM 或均值/方差统计。 [neutron_480](beaver/case7/reason.md)、[dw_19](beaver/case4/reason.md)、[nova_395](beaver/case9/reason.md)

4. **行数一致不代表聚合粒度正确**　同一查询在“活动×学期”预聚合回连与“6 列输出明细”直接 GROUP BY 下都返回 797 行，但总场次数数值完全不同；必须逐项核对聚合指标所依附的分组粒度。 [dw_real_24](beaver/case2/reason.md)

5. **分组键可仅参与计算而不进入最终投影**　当题面要求按主键对计算指标但只输出名称与标题并去重时，应先在主键粒度完成聚合或窗口计算，再在外层对指定输出列执行 DISTINCT，避免把输出列与计算键混为一谈。 [dw_real_2](beaver/case1/reason.md)

6. **严格核对窗口编号与阈值过滤的先后顺序**　在同时存在均值阈值筛选与 ROW_NUMBER() 编号的查询中，先过滤再编号会改变保留记录的序号；需明确窗口计算发生在全量集合还是过滤后子集。 [neutron_258](beaver/case6/reason.md)

7. **窗口排序存在并列值时须警惕 ROWS 与 RANGE 差异**　MySQL 在带 ORDER BY 的窗口函数中省略框架时默认使用 RANGE，会将排序键相同的 peer 行合并累计；若数据存在重复排序键，显式写 ROWS 会与默认 RANGE 产生不同 running sum。 [neutron_550](beaver/case8/reason.md)

8. **ROLLUP 总计行须用 GROUPING() 区分真实 NULL 并对齐标签**　WITH ROLLUP 生成的汇总行默认在分组列填 NULL，既可能与真实 NULL 混淆，也可能不符合参考 SQL 指定的展示标签（如 'TOTAL'），应使用 GROUPING() 显式识别并转换。 [nova_395](beaver/case9/reason.md)

9. **判空不能忽视字符串化的空集合表示**　实际业务表中“空值”常以空 JSON 数组 '[]' 等非零长度字符串存储，仅用 IS NOT NULL 或 TRIM 过滤会漏掉大量无效记录，编写过滤谓词前应检查列的实际取值分布。 [nova_240](beaver/case10/reason.md)

10. **复盘时区分一般 SQL 错误与参考口径或标注缺陷**　并非所有与参考不一致的结果都源于 SQL 逻辑错误：部分差异来自题面未写死的指标/粒度/标签口径，甚至来自参考 SQL 本身的连接膨胀，复盘与修订时需明确区分“纠错”与“对齐参考”。 [dw_real_2](beaver/case1/reason.md)、[dw_real_24](beaver/case2/reason.md)、[dw_real_116](beaver/case3/reason.md)、[neutron_480](beaver/case7/reason.md)、[nova_395](beaver/case9/reason.md)
