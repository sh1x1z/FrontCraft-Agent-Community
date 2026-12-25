#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$NpmCache = $env:FC_CACHE,
    [string]$PlaywrightPath = $env:PW_LOCAL,
    [string]$Chrome = $env:FRONTCRAFT_CHROME,
    [switch]$InstallLockedDependencies
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

function Invoke-Checked([string]$Command, [string[]]$Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Command $($Arguments -join ' ') exited $LASTEXITCODE"
    }
}

if (!$NpmCache) {
    $NpmCache = Invoke-Checked npm.cmd @('--offline', 'config', 'get', 'cache')
}
if (!$PlaywrightPath) {
    $PlaywrightPath = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
}
if (!$Chrome) {
    $Chrome = "$env:ProgramFiles/Google/Chrome/Application/chrome.exe"
}

$NpmCache = (Resolve-Path -LiteralPath $NpmCache).Path
$PlaywrightPath = (Resolve-Path -LiteralPath $PlaywrightPath).Path
$Chrome = (Resolve-Path -LiteralPath $Chrome).Path
if (!(Test-Path -LiteralPath (Join-Path $PlaywrightPath 'package.json') -PathType Leaf)) {
    throw 'Use -PlaywrightPath to point to the installed Playwright package'
}
if (!(Test-Path -LiteralPath $Chrome -PathType Leaf)) {
    throw 'Use -Chrome to point to the Chrome executable'
}

$previous = @{}
$toolEnvironment = @{
    DEEPSEEK_API_KEY = $null
    DASHSCOPE_API_KEY = $null
    FC_CACHE = $NpmCache
    PW_LOCAL = $PlaywrightPath
    FRONTCRAFT_CHROME = $Chrome
    FRONTCRAFT_WORKBENCH_DIST = (Join-Path $PSScriptRoot 'frontcraft/apps/workbench/dist')
}
foreach ($name in $toolEnvironment.Keys) {
    $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    [Environment]::SetEnvironmentVariable($name, $toolEnvironment[$name], 'Process')
}

Push-Location -LiteralPath $PSScriptRoot
try {
    if ($InstallLockedDependencies) {
        Invoke-Checked npm.cmd @('--prefix', 'frontcraft/apps/workbench', 'ci', '--offline',
                                  '--ignore-scripts', '--no-audit', '--no-fund', '--cache', $NpmCache)
    }
    Push-Location frontcraft
    try {
        Invoke-Checked python @('-m', 'unittest', 'discover', '-s', 'tests')
        $generation = Invoke-Checked python @('-X', 'utf8', '-m', 'evals.ticket_generation_evaluation') | ConvertFrom-Json
        if (!$generation.passed -or $generation.records.Count -ne 10 -or $generation.realModel.calls -ne 0) {
            throw 'Ticket generation fixture matrix failed'
        }
        Write-Output "PASS generation fixture matrix: 10/10; real model: $($generation.realModel.status)"
        $legacy = Invoke-Checked python @('-X', 'utf8', '-m', 'evals.ticket_model_evaluation') | ConvertFrom-Json
        $trial = Invoke-Checked python @('-X', 'utf8', '-m', 'evals.ticket_trial_report') | ConvertFrom-Json
        $display = Invoke-Checked python @('-X', 'utf8', '-m', 'evals.ticket_display_evaluation') | ConvertFrom-Json
        $assist = Invoke-Checked python @('-X', 'utf8', '-m', 'evals.ticket_clarification_assist_report') | ConvertFrom-Json
        foreach ($mode in 'offlineRule', 'simulatedResponses') {
            Write-Output "Mode: $mode"
            $legacy.modes.$mode | Select-Object cases, turns, exactReadySpecs | ConvertTo-Json -Compress
            $trial.$mode | Select-Object * -ExcludeProperty details | ConvertTo-Json -Compress
            $trial.$mode.details | Where-Object { !$_.passed } | Select-Object key, actual | ConvertTo-Json -Compress
            $display.$mode | Select-Object @{Name='suite'; Expression={$display.suite}}, cases, turns | ConvertTo-Json -Compress
        }
        $assist | Select-Object suite, boundary, scenarios, caseIds | ConvertTo-Json -Depth 5 -Compress
        $trial.realModel | ConvertTo-Json -Compress
    } finally {
        Pop-Location
    }

    Invoke-Checked node @('--test', 'frontcraft/tests/ticket_copy_draft.test.mjs', 'frontcraft/tests/ticket_designer.test.mjs')
    Invoke-Checked npm.cmd @('--prefix', 'frontcraft/apps/workbench', '--offline', 'run', 'build')
    $browser = 'frontcraft/tests/external_contract_browser.cjs'
    Invoke-Checked node @($browser, '--ticket-designer')
    Invoke-Checked node @($browser)
    Invoke-Checked node @($browser, '--ticket-local-trial')
    Invoke-Checked node @($browser, '--ticket-trial-delivery')
    Invoke-Checked node @($browser, '--ticket-model-delivery')
    Invoke-Checked node @($browser, '--page-spec-delivery')
    Invoke-Checked node @($browser, '--ticket-display-delivery')
    Invoke-Checked pwsh @('-NoProfile', '-File', 'tests/Test-TicketDelivery.ps1')
    Invoke-Checked node @($browser, '--ticket-generation', '--second-round')
    Invoke-Checked node @($browser, '--ticket-generation', '--second-round', '--bailian')
    Invoke-Checked node @($browser, '--ticket-generation', '--clarification', '--bailian')
    Invoke-Checked node @($browser, '--ticket-generation', '--unknown-usage')
    Invoke-Checked node @($browser, '--ticket-generation', '--settled-invalid')
    Invoke-Checked node @($browser, '--ticket-generation', '--ordinal-mismatch')
    Invoke-Checked node @($browser, '--ticket-generation', '--partial-ready')
    Invoke-Checked node @($browser, '--ticket-generation', '--refused')
    Invoke-Checked node @($browser, '--ticket-generation-build')
    Invoke-Checked node @($browser, '--ticket-generation-delivery')
    'PASS offline ticket copy acceptance'
} finally {
    Pop-Location
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
    }
}
