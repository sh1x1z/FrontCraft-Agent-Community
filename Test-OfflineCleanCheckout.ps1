#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Destination,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$ExpectedCommit,
    [string]$NpmCache,
    [string]$PlaywrightPath = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright",
    [string]$Chrome = "$env:ProgramFiles/Google/Chrome/Application/chrome.exe",
    [switch]$PreflightOnly
)

$ErrorActionPreference = 'Stop'
$head = git -C $PSScriptRoot rev-parse --verify HEAD
if ($LASTEXITCODE -or $head -ne $ExpectedCommit) { throw 'Source HEAD mismatch' }
$target = [IO.Path]::GetFullPath($Destination, $PWD.Path)
if (Test-Path -LiteralPath $target) { throw 'Destination already exists' }
if ($target.StartsWith($PSScriptRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Choose a destination outside the source tree'
}
if (!$NpmCache) {
    $NpmCache = npm.cmd --offline config get cache
    if ($LASTEXITCODE) { throw 'Unable to locate npm cache' }
}
$cache = (Resolve-Path -LiteralPath $NpmCache).Path
$playwright = (Resolve-Path -LiteralPath $PlaywrightPath).Path
$browser = (Resolve-Path -LiteralPath $Chrome).Path
Import-Module (Join-Path $PSScriptRoot 'OfflineEnvironment.psm1') -Force
$report = Get-OfflineEnvironmentReport -Full -NpmCache $cache -PlaywrightPath $playwright -Chrome $browser
if ($report.result -ne 'passed') {
    throw "Blocked prerequisites: $(($report.checks | Where-Object status -eq 'blocked').id -join ', ')"
}
if ($PreflightOnly) {
    Write-Output "Preflight only: $head; no checkout or tests performed"
    return
}

function Assert-CleanCheckout {
    $actual = git -C $target rev-parse --verify HEAD
    if ($LASTEXITCODE -or $actual -ne $head) { throw 'Checkout HEAD mismatch' }
    $branch = git -C $target branch --show-current
    if ($LASTEXITCODE -or $branch) { throw 'Expected detached HEAD' }
    $changes = git -C $target status --porcelain --untracked-files=all
    if ($LASTEXITCODE -or $changes) { throw 'Expected a clean checkout' }
}

git -C $PSScriptRoot worktree add --detach $target $head
if ($LASTEXITCODE) { throw 'Cannot create independent checkout' }
Assert-CleanCheckout
Push-Location -LiteralPath $target
try {
    # Clear model credentials and source overrides only in the verification process.
    pwsh -NoProfile -Command {
        param($cache, $playwright, $browser)
        $ErrorActionPreference = 'Stop'
        $env:DEEPSEEK_API_KEY = $null
        $env:DASHSCOPE_API_KEY = $null
        $env:FRONTCRAFT_WORKBENCH_DIST = $null
        $env:PYTHONPATH = $null
        $env:PYTHON_EXE = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
        $env:PYTHONIOENCODING = 'utf-8'
        $env:npm_config_offline = 'true'
        $env:PW_LOCAL = $playwright
        $env:FRONTCRAFT_CHROME = $browser
        Import-Module ./OfflineEnvironment.psm1 -Force
        foreach ($check in 'CleanCheckout','OfflineEnvironment','OfflineWorkflow','Documentation','CandidateConsistency','RepositoryHygiene') {
            Invoke-OfflineChecked pwsh @('-NoProfile','-File',"tests/Test-$check.ps1") $check
        }
        Invoke-OfflineChecked pwsh @('-NoProfile','-File','Test-OfflineDeveloper.ps1','-Full',
            '-InstallLockedDependencies','-NpmCache',$cache,'-PlaywrightPath',$playwright,'-Chrome',$browser) 'developer-full'
        $tests = @(Get-ChildItem frontcraft/tests/*.test.mjs -File | ForEach-Object FullName)
        if (!$tests.Count) { throw 'No Node tests found' }
        Invoke-OfflineChecked node (@('--test') + $tests) 'node-tests'
        $script = 'frontcraft/tests/external_contract_browser.cjs'
        Invoke-OfflineChecked node @($script,'--ticket-model-status') 'ticket-status'
        Invoke-OfflineChecked node @($script,'--ticket-approval') 'deepseek-approval'
        Invoke-OfflineChecked node @($script,'--ticket-approval','--bailian') 'bailian-approval'
    } -Args $cache, $playwright, $browser
    if ($LASTEXITCODE) { throw 'Independent offline verification failed' }
} finally {
    Pop-Location
}
Assert-CleanCheckout
Write-Output "PASS independent clean checkout: $head"
