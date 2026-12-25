#requires -Version 7.0
[CmdletBinding()]
param(
    [int]$Port = 8000,
    [string]$Database = (Join-Path $env:LOCALAPPDATA 'FrontCraft\offline-demo.sqlite3')
)

$ErrorActionPreference = 'Stop'
$originalKey = $env:DEEPSEEK_API_KEY
$originalDashScopeKey = $env:DASHSCOPE_API_KEY
Push-Location (Join-Path $PSScriptRoot 'frontcraft')
try {
    # The public demo is deliberately offline; do not pass a model credential to the child process.
    $env:DEEPSEEK_API_KEY = $null
    $env:DASHSCOPE_API_KEY = $null
    npm.cmd --prefix apps/workbench run build
    if ($LASTEXITCODE -ne 0) { throw "工作台构建失败，退出码 $LASTEXITCODE" }

    $databasePath = [IO.Path]::GetFullPath($Database)
    $databaseDirectory = Split-Path -Parent $databasePath
    New-Item -ItemType Directory -Path $databaseDirectory -Force | Out-Null
    Write-Host "离线工作台： http://127.0.0.1:$Port"
    Write-Host "数据库： $databasePath"
    Write-Host '使用固定响应和合成数据；不会调用真实模型。按 Ctrl+C 停止。'
    python -m apps.api --db $databasePath --port $Port --workbench
    if ($LASTEXITCODE -ne 0) { throw "工作台服务异常退出，退出码 $LASTEXITCODE" }
} finally {
    $env:DEEPSEEK_API_KEY = $originalKey
    $env:DASHSCOPE_API_KEY = $originalDashScopeKey
    Pop-Location
}
