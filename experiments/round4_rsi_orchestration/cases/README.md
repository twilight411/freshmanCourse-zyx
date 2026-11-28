# BIRD 与 BEAVER 工作流验收案例

BIRD 和 BEAVER 各 10 题，共用 [RSI 案例工作流页面](http://127.0.0.1:3001/case-workflows)。在页面选择数据集和案例，再点「运行此案例」。N1–N6 展示题意、表绑定、调整理由、SQL 校验、只读执行和结果比对。浏览器经 Next.js 将保存的编排连线传给本地 Python 工作流服务，由服务从对应后端 JSON 读取三条 SQL 并现场执行。

每题目录都使用同一个编号。frontend.json 是页面实际读取的调整后编排，backend.json 是服务实际读取的确定版 SQL 与节点配置，result.json 由本次数据库查询生成，reason.md 说明调整原因与结果。运行结果记录三路行数、不同元组数、少量样本、结果集摘要和时间。BEAVER 的文本样本做了省略，比较使用完整的实际返回值。

BIRD 复用第 4 轮中 10 道已有规则修复题，分别取冻结的 N3 关、开 SQL。BEAVER 选取本地逐题审计里已有的初稿与修订 SQL，覆盖 DW Real、DW、Neutron 和 Nova。此次验收是固定 SQL 的本地数据库重跑，反映这 20 道已选案例的修订效果。BIRD 使用 SQLite 精确结果集，BEAVER 使用原本地审计的 MySQL 口径，保留 SQL NULL，其他值按去空格字符串比较。两者都忽略行顺序和重复行，要求输出列数一致。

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

## BIRD 的 10 题

| 编号 | 原始题号 | 调整内容 | 前端 | 后端 | 实跑 | 原因 |
| --- | --- | --- | --- | --- | --- | --- |
| case1 | D24-0009 | 跨表字段与存储值重绑 | [JSON](bird/case1/frontend.json) | [JSON](bird/case1/backend.json) | [0 → 1](bird/case1/result.json) | [说明](bird/case1/reason.md) |
| case2 | D24-0048 | 比率共用同一总体 | [JSON](bird/case2/frontend.json) | [JSON](bird/case2/backend.json) | [0 → 1](bird/case2/result.json) | [说明](bird/case2/reason.md) |
| case3 | D24-0199 | 按分子去重计数 | [JSON](bird/case3/frontend.json) | [JSON](bird/case3/backend.json) | [0 → 1](bird/case3/result.json) | [说明](bird/case3/reason.md) |
| case4 | D24-0440 | 译名绑定到 foreign_data | [JSON](bird/case4/frontend.json) | [JSON](bird/case4/backend.json) | [0 → 1](bird/case4/result.json) | [说明](bird/case4/reason.md) |
| case5 | D24-0882 | 以赛事名筛选首年 | [JSON](bird/case5/frontend.json) | [JSON](bird/case5/backend.json) | [0 → 1](bird/case5/result.json) | [说明](bird/case5/reason.md) |
| case6 | D24-1013 | 用赛事范围约束圈速计算 | [JSON](bird/case6/frontend.json) | [JSON](bird/case6/backend.json) | [0 → 1](bird/case6/result.json) | [说明](bird/case6/reason.md) |
| case7 | D24-1015 | 赛事范围同时约束速度与车手 | [JSON](bird/case7/frontend.json) | [JSON](bird/case7/backend.json) | [0 → 1](bird/case7/result.json) | [说明](bird/case7/reason.md) |
| case8 | D24-1016 | 定位单场赛事中的最快圈速 | [JSON](bird/case8/frontend.json) | [JSON](bird/case8/backend.json) | [0 → 1](bird/case8/result.json) | [说明](bird/case8/reason.md) |
| case9 | D24-1258 | 区分 RF 和 RA 字段 | [JSON](bird/case9/frontend.json) | [JSON](bird/case9/backend.json) | [0 → 1](bird/case9/result.json) | [说明](bird/case9/reason.md) |
| case10 | D24-1475 | 把月行重聚合为客户年度 | [JSON](bird/case10/frontend.json) | [JSON](bird/case10/backend.json) | [0 → 1](bird/case10/result.json) | [说明](bird/case10/reason.md) |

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
