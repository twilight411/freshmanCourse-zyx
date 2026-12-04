# RSI Flow · BIRD 两题手工验收

当前本地试点已接入 `rsi-data-platform` 前端和后端 `dev_examples` 的 Java FlowEngine。前端负责提交任务和读取状态，Java 按 `@cn.edu.whu/FLOW_RSI_N1_N6` 推进六个节点，Python 逐节点执行。Java 改动位于 `RSI/.runtime/backend-dev-examples-review` 的本地 `dev_examples` 检出，尚未提交到远端。

试点支持 `D24-0440` 和 `D24-1475`，每题有 N3 关闭和开启两组。N1/N2 复用冻结输入，N4 复用各组已保存的模型候选并重新做 AST 校验，N3 规则匹配和 N5 SQLite 查询现场执行。Gold EX 由 N6 之后的独立评分计算。启动和试点运行无需模型 API Key。

GPT‑6 Luna 的 1,534 题全量对照是另一份历史实验。其已归档 EX 为直接生成 902/1,534、原 N1–N6 工作流 949/1,534。当前 Java 接入的验收结果对应上述两题回放。 [Luna 实验导出说明](/D:/Text2SQL/RSI/audit/n3-query-memory/luna-experiment-export/README.md)

## 1. 启动服务

在三个 PowerShell 窗口分别运行以下命令，保留窗口查看日志。命令复用工作区里的 Python 依赖、Java 8、Maven 缓存、Node 24 和前端依赖。

### 窗口 A · Python 节点执行器

```powershell
Set-Location 'D:\Text2SQL'
$env:PYTHONPATH = (Resolve-Path 'RSI/.runtime/rsi-memory-python').Path
$env:PYTHONIOENCODING = 'utf-8'
python RSI/services/rsi-memory-agent/rsi_dev_examples_bridge.py --port 8771
```

看到 `BIRD pilot ready at 127.0.0.1:8771` 后继续。

### 窗口 B · Java 后端

已有可执行 JAR 时可直接启动。如果改过 Java 或 Flow JSON，先在窗口 B 执行下面的构建命令。

```powershell
Set-Location 'D:\Text2SQL'
$runtime = (Resolve-Path 'RSI/.runtime').Path
$backend = Join-Path $runtime 'backend-dev-examples-review'
$env:JAVA_HOME = Join-Path $runtime 'jdk1.8.0_514'
$env:Path = (Join-Path $env:JAVA_HOME 'bin') + ';' + $env:Path
$maven = Join-Path $runtime 'apache-maven-3.9.12/bin/mvn.cmd'
$settings = Join-Path $runtime 'maven-offline-repositories.xml'
$mavenRepo = Join-Path $runtime 'maven-repository'
& $maven -o -B -ntp -s $settings "-Dmaven.repo.local=$mavenRepo" `
  -f (Join-Path $backend 'pom.xml') -pl core-starter -am package -DskipTests
```

在窗口 B 启动 Java，等待 `Started AppStarter` 和 FlowEngine 初始化结束。以下 SQLite URL 用于本地 Spring 数据源初始化。两道题实际查询的数据库由 Python 按题目的 `db_id` 选择。

```powershell
Set-Location 'D:\Text2SQL'
$rsi = (Resolve-Path RSI).Path
$runtime = Join-Path $rsi '.runtime'
$backend = Join-Path $runtime 'backend-dev-examples-review'
$env:JAVA_HOME = Join-Path $runtime 'jdk1.8.0_514'
$env:Path = (Join-Path $env:JAVA_HOME 'bin') + ';' + $env:Path
$jar = Join-Path $backend 'core-starter/target/core-starter-1.0.0-executable.jar'
$jdbc = Join-Path $runtime 'sqlite-jdbc-3.46.1.3.jar'
$localDb = 'jdbc:sqlite:file:///D:/Text2SQL/data/bird-dev/dev_databases/california_schools/california_schools.sqlite?mode=ro'
Set-Location $backend
& (Join-Path $env:JAVA_HOME 'bin/java.exe') "-Dloader.path=$jdbc" -cp $jar org.springframework.boot.loader.PropertiesLauncher `
  --spring.profiles.active=local --server.address=127.0.0.1 --server.port=18124 `
  --spring.cloud.discovery.enabled=false --spring.cloud.config.enabled=false --eureka.client.enabled=false `
  --spring.datasource.driver-class-name=org.sqlite.JDBC "--spring.datasource.url=$localDb" `
  --spring.datasource.druid.initial-size=1 '--spring.datasource.druid.validation-query=SELECT 1' `
  --rsi.bird-pilot.enabled=true --rsi.bird-pilot.sidecar-port=8771
```

### 窗口 C · RSI 前端

```powershell
Set-Location 'D:\Text2SQL\RSI\rsi-data-platform'
$env:RSI_SPRING_URL = 'http://127.0.0.1:18124'
$env:RSI_BIRD_PILOT = '1'
$env:NEXT_TELEMETRY_DISABLED = '1'
& ..\.runtime\nvm\v24.22.3\node.exe node_modules/next/dist/bin/next dev --hostname 127.0.0.1 --port 3019
```

打开 [BIRD 节点对照页](http://127.0.0.1:3019/dev-examples-bird)。也可从 RSI 首页点击「BIRD 节点对照」。`RSI_BIRD_PILOT=1` 使用独立的 Next.js 构建目录，可与此前运行在 3000 的前端并存。

## 2. 手工点跑和查看结果

1. 在下拉框选 `D24-0440`，点击「运行两组对照」，等待两张卡片显示「已交付」。
2. 展开 N1 到 N6。N3 查看 `memory_enabled` 和规则 ID，N4 查看 `sql` 与 `findings`，N5 查看实际行，N6 查看交付状态。顶部的「独立 EX」对应 Java 响应里的 `benchmark.ex`。
3. 切换 `D24-1475`，重复上述操作。每次点击也可以单独运行某一组。

| 题号 | N3 关闭时的 N5 | N3 开启时的规则 | N3 开启时的 N5 | 独立 EX 关闭 → 开启 |
| --- | --- | --- | --- | --- |
| D24-0440 | 0 行 | `CARD_LOCALIZED_TITLE` | `[["Portuguese (Brazil)"]]` | 0 → 1 |
| D24-1475 | `[[1746]]` | `DEBIT_YEARLY_CUSTOMER_GRAIN` | `[[1123]]` | 0 → 1 |

浏览器开发者工具的 Network 面板中，两组对照各发一次 `POST /rsi-spring/bird-workflow/runs`，随后按 `runId` 发 GET 轮询。窗口 B 可看到 Java FlowEngine 执行六个事件，窗口 A 按 `runId` 显示相同的一串 N1–N6 单节点请求。

## 3. 用命令检查

另开检查窗口。健康检查只访问服务。加 `-Replay` 会通过前端代理提交两题四次离线回放，检查六节点、N3 规则、N5 行值和独立 EX。

```powershell
Set-Location 'D:\Text2SQL'
& .\RSI\audit\n3-query-memory\Check-RsiBirdPilot.ps1
& .\RSI\audit\n3-query-memory\Check-RsiBirdPilot.ps1 -Replay
```

也可以手动提交一组，再通过 `runId` 查询。下例执行 D24-0440 的 N3 开启组。收到 `running` 时再执行 GET，直到 `delivered`。

```powershell
$api = 'http://127.0.0.1:3019/rsi-spring/bird-workflow/runs'
$headers = @{ 'Idempotency-Key' = [guid]::NewGuid().ToString() }
$body = @{ caseId = 'D24-0440'; memoryEnabled = $true } | ConvertTo-Json -Compress
$started = Invoke-RestMethod -Method Post -Uri $api -Headers $headers -ContentType 'application/json' -Body $body
$result = Invoke-RestMethod -Uri "$api/$($started.runId)"
$result | ConvertTo-Json -Depth 40
```

Java 地址 `http://127.0.0.1:18124/api/local/bird-workflow/runs` 支持相同的 POST 和 GET，可用于单独排查前端代理。Python 健康地址是 `http://127.0.0.1:8771/internal/health`，预期返回 `ok: true` 和 `mode: archived_model_replay`。

如果前端启动后代理请求失败，先核对窗口 C 的 `RSI_SPRING_URL`。提交任务的 POST 返回 404 时，核对窗口 B 的 `local` 配置和 `rsi.bird-pilot.enabled=true`。出现 `PYTHON_STAGE_UNAVAILABLE` 时，检查窗口 A 和端口 8771。端口占用可先用下面的命令确认进程，再调整对应端口和代理参数。

```powershell
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
  Where-Object LocalPort -in 8771,18124,3019 |
  Select-Object LocalAddress,LocalPort,OwningProcess
```

演示运行状态保存在 Java 进程内。Java 重启后，从页面重新提交即可得到新 `runId`。运行完成后，用 `Ctrl+C` 停止各服务窗口。

## 4. 查看源文件与验收证据

| 用途 | 文件 |
| --- | --- |
| Web 页面 | [page.tsx](/D:/Text2SQL/RSI/rsi-data-platform/app/dev-examples-bird/page.tsx) |
| 前端代理 | [next.config.ts](/D:/Text2SQL/RSI/rsi-data-platform/next.config.ts) |
| N1–N6 流程图 | [flow-rsi-n1-n6.json](/D:/Text2SQL/RSI/.runtime/backend-dev-examples-review/core-flow/src/main/resources/flow/Orchestration/flow-rsi-n1-n6.json) |
| Java 节点注册 | [FlowCodeRsiStages.java](/D:/Text2SQL/RSI/.runtime/backend-dev-examples-review/core-web/src/main/java/com/horsecoder/common/whuTalent/core/flow/FlowCodeRsiStages.java) |
| Java 运行入口 | [BirdPilotController.java](/D:/Text2SQL/RSI/.runtime/backend-dev-examples-review/core-web/src/main/java/com/horsecoder/common/whuTalent/core/flow/BirdPilotController.java) |
| Java 阶段推进和状态 | [BirdPilotRuns.java](/D:/Text2SQL/RSI/.runtime/backend-dev-examples-review/core-web/src/main/java/com/horsecoder/common/whuTalent/core/flow/BirdPilotRuns.java) |
| Python 执行与独立评分 | [rsi_dev_examples_bridge.py](/D:/Text2SQL/RSI/services/rsi-memory-agent/rsi_dev_examples_bridge.py) |
| N3 开关的历史回放输入 | [N3 开启](/D:/Text2SQL/RSI/audit/bird_dev2024_scoped_memory_115_final.json) · [N3 关闭](/D:/Text2SQL/RSI/audit/bird_dev2024_n3_off_115.json) |
| 原浏览器验收 | [四次浏览器运行记录](/D:/Text2SQL/RSI/audit/n3-query-memory/dev-examples-bird-browser-verification.json) · [D24-0440 截图](/D:/Text2SQL/RSI/audit/n3-query-memory/dev-examples-D24-0440.png) · [D24-1475 截图](/D:/Text2SQL/RSI/audit/n3-query-memory/dev-examples-D24-1475.png) |
