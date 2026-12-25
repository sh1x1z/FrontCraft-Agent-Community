#requires -Version 7.0
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$original = $env:LOCALAPPDATA, $env:DEEPSEEK_API_KEY, $env:DASHSCOPE_API_KEY
try {
    $env:LOCALAPPDATA = [IO.Directory]::CreateTempSubdirectory('frontcraft-handoff-').FullName
    $env:DEEPSEEK_API_KEY = $env:DASHSCOPE_API_KEY = 'offline-sentinel'
    $db = Join-Path $env:LOCALAPPDATA 'FrontCraft/runtime.sqlite3'
    $invocations = [Collections.Generic.List[string]]::new()
    function npm.cmd {
        if ($env:DEEPSEEK_API_KEY -or $env:DASHSCOPE_API_KEY) { throw 'unexpected key during build' }
        $invocations.Add('build')
        $global:LASTEXITCODE = 0
    }
    function python {
        if ($env:DEEPSEEK_API_KEY -or $env:DASHSCOPE_API_KEY) { throw 'unexpected key during delivery' }
        foreach ($flag in $db, '8123', '--build-cache', '--browser-cache', '--browser-evidence', '--playwright-path') {
            if ($args -notcontains $flag) { throw "Missing argument: $flag" }
        }
        if ($args -contains '--ticket-live' -or $args -contains '--live') { throw 'Unexpected model mode' }
        $invocations.Add('serve')
        $global:LASTEXITCODE = 0
    }
    $settings = @{ Port=8123; NpmCache=$root; PlaywrightPath=$root }
    $launcher = Join-Path $root 'Start-TicketDelivery.ps1'
    try { & $launcher @settings; throw 'Missing database accepted' }
    catch { if ($_.Exception.Message -notmatch '原任务数据库') { throw } }
    New-Item -ItemType File -Path $db -Force | Out-Null
    & $launcher @settings
    if (($invocations -join ',') -ne 'build,serve') { throw 'Incorrect order' }
    if ($env:DEEPSEEK_API_KEY -ne 'offline-sentinel' -or $env:DASHSCOPE_API_KEY -ne 'offline-sentinel') {
        throw 'Environment not restored'
    }
    'PASS ticket delivery launcher'
} finally {
    $env:LOCALAPPDATA, $env:DEEPSEEK_API_KEY, $env:DASHSCOPE_API_KEY = $original
}
