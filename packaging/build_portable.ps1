[CmdletBinding()]
param(
    [string] $Python,
    [string] $Destination,
    [switch] $StageOnly
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $Root '.venv\Scripts\python.exe' }
if (-not $Destination) { $Destination = Join-Path $Root 'dist' }
$Options = @('--dist', $Destination)
if ($StageOnly) { $Options += '--stage-only' }
& $Python -X utf8 (Join-Path $PSScriptRoot 'build_windows.py') @Options
if ($LASTEXITCODE -ne 0) { throw "Portable build failed with exit code $LASTEXITCODE" }
