$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Use-RsiEnvironment.ps1')

node (Join-Path $PSScriptRoot 'build-visual-demo.cjs')
if ($LASTEXITCODE -ne 0) {
    throw "Visual demo build exited with code $LASTEXITCODE."
}
