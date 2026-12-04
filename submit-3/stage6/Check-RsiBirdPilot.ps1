[CmdletBinding()]
param(
    [string]$Frontend = 'http://127.0.0.1:3019',
    [string]$Java = 'http://127.0.0.1:18124',
    [string]$Python = 'http://127.0.0.1:8771',
    [switch]$Replay
)

$ErrorActionPreference = 'Stop'
$Frontend = $Frontend.TrimEnd('/')
$Java = $Java.TrimEnd('/')
$Python = $Python.TrimEnd('/')
$flowId = '@cn.edu.whu/FLOW_RSI_N1_N6'
$mode = 'archived_model_replay'
$stageNames = @('N1', 'N2', 'N3', 'N4', 'N5', 'N6')

$health = Invoke-RestMethod -Uri "$Python/internal/health" -TimeoutSec 5
if ($health.ok -ne $true -or $health.mode -cne $mode) {
    throw "Unexpected Python pilot health response at $Python"
}
Write-Host "Python OK ($mode)"

$docs = Invoke-RestMethod -Uri "$Java/v2/api-docs" -TimeoutSec 10
if (-not $docs.paths.PSObject.Properties['/api/local/bird-workflow/runs']) {
    throw "Java pilot endpoint absent at $Java. Check the dev_examples build and local pilot flag."
}
Write-Host "Java OK (pilot endpoint registered)"

$page = Invoke-WebRequest -Uri "$Frontend/dev-examples-bird" -UseBasicParsing -TimeoutSec 75
if ($page.StatusCode -ne 200 -or $page.Content -notmatch 'BIRD.+dev_examples') {
    throw "RSI pilot page absent at $Frontend"
}
Write-Host "RSI frontend OK ($Frontend/dev-examples-bird)"

$api = "$Frontend/rsi-spring/bird-workflow/runs"
$probeId = [guid]::NewGuid().ToString()
try {
    Invoke-RestMethod -Uri "$api/$probeId" -TimeoutSec 10 | Out-Null
    throw "An unknown run was accepted by $api"
} catch {
    $response = $_.Exception.Response
    if ($null -eq $response -or [int]$response.StatusCode -ne 404 -or
        $_.ErrorDetails.Message -notmatch 'Pilot run not found') {
        throw
    }
}
Write-Host 'RSI proxy OK (Java returned the expected 404 for a nonexistent run)'

if (-not $Replay) {
    return
}

$expected = @(
    @{ CaseId = 'D24-0440'; Memory = $false; Rows = '[]'; Ex = 0; Rule = '' }
    @{ CaseId = 'D24-0440'; Memory = $true; Rows = '[["Portuguese (Brazil)"]]'; Ex = 1; Rule = 'CARD_LOCALIZED_TITLE' }
    @{ CaseId = 'D24-1475'; Memory = $false; Rows = '[[1746]]'; Ex = 0; Rule = '' }
    @{ CaseId = 'D24-1475'; Memory = $true; Rows = '[[1123]]'; Ex = 1; Rule = 'DEBIT_YEARLY_CUSTOMER_GRAIN' }
)

foreach ($entry in $expected) {
    $label = "$($entry.CaseId) N3=$($entry.Memory)"
    $body = @{ caseId = $entry.CaseId; memoryEnabled = $entry.Memory } | ConvertTo-Json -Compress
    $headers = @{ 'Idempotency-Key' = [guid]::NewGuid().ToString() }
    $run = Invoke-RestMethod -Method Post -Uri $api -Headers $headers -ContentType 'application/json' -Body $body -TimeoutSec 10
    $runId = $run.runId
    if (-not $runId) {
        throw "$label did not return a run ID"
    }
    $deadline = [DateTime]::UtcNow.AddMinutes(4)
    while ($run.status -eq 'running') {
        if ([DateTime]::UtcNow -ge $deadline) {
            throw "$label timed out while polling $runId"
        }
        Start-Sleep -Milliseconds 350
        $run = Invoke-RestMethod -Uri "$api/$runId" -TimeoutSec 10
    }

    if ($run.status -ne 'delivered' -or $run.flowId -cne $flowId -or $run.mode -cne $mode -or
        $run.caseId -cne $entry.CaseId -or $run.memoryEnabled -ne $entry.Memory) {
        $details = ConvertTo-Json -InputObject $run -Depth 25 -Compress
        throw "$label failed the delivery or flow check ($runId): $details"
    }
    if (($run.stages.PSObject.Properties.Name -join ',') -cne ($stageNames -join ',')) {
        throw "$label returned unexpected stage names or order"
    }
    foreach ($name in $stageNames) {
        if ($run.stages.$name.status -ne 'done') {
            throw "$label stage $name did not complete ($runId)"
        }
    }
    $rows = ConvertTo-Json -InputObject $run.stages.N5.details.rows -Depth 20 -Compress
    $rules = @($run.stages.N3.details.activated_recovery_rules | ForEach-Object { $_.id }) -join ','
    if ($rows -cne $entry.Rows -or $null -eq $run.benchmark.ex -or $run.benchmark.ex -ne $entry.Ex -or
        $run.stages.N3.details.memory_enabled -ne $entry.Memory -or $rules -cne $entry.Rule -or
        -not $run.stages.N4.details.sql -or $run.stages.N6.details.sql -cne $run.stages.N4.details.sql) {
        throw "$label failed the rule, SQL, row or EX check ($runId)"
    }
    [pscustomobject]@{
        CaseId = $entry.CaseId
        N3 = $entry.Memory
        RunId = $runId
        Rules = $rules
        Rows = $rows
        EX = $run.benchmark.ex
    }
}
