#requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateRange(1,65535)][int]$Port = 8000,
    [Parameter(Mandatory)][string]$NpmCache,
    [string]$PlaywrightPath = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
)

$ErrorActionPreference = 'Stop'
$database = Join-Path $env:LOCALAPPDATA 'FrontCraft/runtime.sqlite3'
if (!(Test-Path -LiteralPath $database -PathType Leaf)) { throw '未找到原任务数据库，不能恢复交付。' }
$cache = (Resolve-Path -LiteralPath $NpmCache).Path
$playwright = (Resolve-Path -LiteralPath $PlaywrightPath).Path
$evidence = Join-Path $env:LOCALAPPDATA 'FrontCraft/evidence'
$original = $env:DEEPSEEK_API_KEY, $env:DASHSCOPE_API_KEY
Push-Location (Join-Path $PSScriptRoot 'frontcraft')
try {
    $env:DEEPSEEK_API_KEY = $null
    $env:DASHSCOPE_API_KEY = $null
    npm.cmd --offline --prefix apps/workbench run build
    if ($LASTEXITCODE) { throw '工作台构建失败，未启动交付服务。' }
    Write-Host "无模型交付模式：http://127.0.0.1:$Port · 请在原浏览器选择「导入外部契约 → 恢复交接版本」。"
    python -m apps.api --db $database --port $Port --workbench --build-cache $cache `
        --browser-cache $cache --browser-evidence $evidence --playwright-path $playwright
    if ($LASTEXITCODE) { throw '交付服务未正常退出。请确认已停止真实模式并使用相同端口。' }
} finally {
    $env:DEEPSEEK_API_KEY, $env:DASHSCOPE_API_KEY = $original
    Pop-Location
}
