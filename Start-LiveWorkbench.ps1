$ErrorActionPreference = 'Stop'
$originalKey = $env:DEEPSEEK_API_KEY
$apiKey = $originalKey
if ([string]::IsNullOrWhiteSpace($apiKey)) {
    $apiKey = [Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY', 'User')
}
if ([string]::IsNullOrWhiteSpace($apiKey)) {
    throw '未配置 DEEPSEEK_API_KEY，请先设置用户环境变量。'
}

Push-Location -LiteralPath (Join-Path $PSScriptRoot 'frontcraft')
try {
    # 构建工具不需要模型密钥。
    $env:DEEPSEEK_API_KEY = $null
    npm.cmd --prefix apps/workbench run build
    if ($LASTEXITCODE -ne 0) {
        throw "工作台构建失败，已取消启动（退出码 $LASTEXITCODE）。"
    }

    $env:DEEPSEEK_API_KEY = $apiKey
    $database = Join-Path $env:LOCALAPPDATA 'FrontCraft\runtime.sqlite3'
    Write-Host '请保留当前窗口，逐次核对付费请求。回车取消本次请求，Ctrl+C 停止服务。'
    python -m apps.api --db $database --port 8000 --workbench --live
    if ($LASTEXITCODE -ne 0) {
        throw "工作台服务异常退出（退出码 $LASTEXITCODE）。"
    }
} finally {
    $env:DEEPSEEK_API_KEY = $originalKey
    Pop-Location
}
