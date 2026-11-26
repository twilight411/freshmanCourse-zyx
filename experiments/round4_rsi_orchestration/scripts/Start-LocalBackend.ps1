param(
    [ValidateRange(1, 65535)]
    [int]$Port = 30846,

    [string]$BirdDatabase = (Join-Path $PSScriptRoot '..\data\bird-dev\dev_databases\california_schools\california_schools.sqlite')
)

$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot '.runtime'
if (Test-Path -LiteralPath (Join-Path $runtime 'node24-version.txt')) {
    . (Join-Path $PSScriptRoot 'Use-RsiEnvironment.ps1')
}
$driver = Join-Path $runtime 'sqlite-jdbc-3.46.1.3.jar'
$backend = Join-Path $PSScriptRoot 'rsi-data-spring-boot'
$jar = Join-Path $backend 'core-starter\target\core-starter-1.0.0-executable.jar'

if (-not (Test-Path -LiteralPath $driver -PathType Leaf)) {
    throw "SQLite JDBC driver is missing: $driver"
}
if (-not (Test-Path -LiteralPath $jar -PathType Leaf)) {
    throw "Build the Spring Boot JAR first: $jar"
}
if (-not (Test-Path -LiteralPath $BirdDatabase -PathType Leaf)) {
    throw "BIRD Dev california_schools database is missing: $BirdDatabase"
}
$databaseUri = ([uri](Resolve-Path -LiteralPath $BirdDatabase).ProviderPath).AbsoluteUri

$arguments = @(
    "-Dloader.path=$driver"
    '-cp', $jar
    'org.springframework.boot.loader.PropertiesLauncher'
    '--spring.profiles.active=local'
    '--server.address=127.0.0.1'
    "--server.port=$Port"
    '--spring.cloud.discovery.enabled=false'
    '--spring.cloud.config.enabled=false'
    '--eureka.client.enabled=false'
    '--spring.datasource.driver-class-name=org.sqlite.JDBC'
    "--spring.datasource.url=jdbc:sqlite:${databaseUri}?mode=ro"
    '--spring.datasource.druid.initial-size=1'
    '--spring.datasource.druid.validation-query=SELECT 1'
    '--rsi.local.bird.enabled=true'
)

Push-Location -LiteralPath $backend
try {
    & java @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Spring Boot exited with code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}
