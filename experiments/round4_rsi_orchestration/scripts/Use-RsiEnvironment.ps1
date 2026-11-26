$runtime = Join-Path $PSScriptRoot '.runtime'
$nodeReleaseFile = Join-Path $runtime 'node24-version.txt'
$javaDirectoryFile = Join-Path $runtime 'jdk8-directory.txt'

if (-not (Test-Path -LiteralPath $nodeReleaseFile)) {
    throw 'The RSI Node 24 version file is missing.'
}

$env:NVM_HOME = Join-Path $runtime 'nvm'
$env:NVM_SYMLINK = Join-Path $runtime 'node'
$nodeRelease = (Get-Content -LiteralPath $nodeReleaseFile -Raw).Trim()
$nodeDirectory = Join-Path $env:NVM_HOME "v$nodeRelease"
$packageManagers = Join-Path $runtime 'managers\node_modules\.bin'

if (-not (Test-Path -LiteralPath (Join-Path $nodeDirectory 'node.exe'))) {
    throw "Node $nodeRelease is missing from the RSI NVM directory."
}

$runtimePaths = @($nodeDirectory, $env:NVM_HOME, $packageManagers)
if (Test-Path -LiteralPath $javaDirectoryFile) {
    $javaDirectory = (Get-Content -LiteralPath $javaDirectoryFile -Raw).Trim()
    $env:JAVA_HOME = Join-Path $runtime $javaDirectory
    $runtimePaths += Join-Path $env:JAVA_HOME 'bin'
    $runtimePaths += Join-Path $runtime 'apache-maven-3.9.12\bin'
}

$previousPaths = $env:Path -split ';' | Where-Object { $_ -notin $runtimePaths }
$env:Path = (($runtimePaths + $previousPaths) -join ';')
$env:NPM_CONFIG_CACHE = Join-Path $runtime 'npm-cache'
$env:YARN_CACHE_FOLDER = Join-Path $runtime 'yarn-cache'
$env:NEXT_TELEMETRY_DISABLED = '1'
