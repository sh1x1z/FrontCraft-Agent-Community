#requires -Version 7.0
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$modulePath = Join-Path $PSScriptRoot '..\OfflineEnvironment.psm1'
Import-Module $modulePath -Force

function Assert-Equal($Expected, $Actual, [string]$Message) {
    if ($Expected -ne $Actual) {
        throw "$Message (expected '$Expected', got '$Actual')"
    }
}

$quick = Get-OfflineEnvironmentReport
Assert-Equal 'passed' $quick.result 'Quick preflight should pass when quick tools are available'
Assert-Equal 'powershell,python,npm' (($quick.checks | ForEach-Object id) -join ',') 'Quick checks should be stable and scoped'

$full = Get-OfflineEnvironmentReport -Full -NpmCache (Join-Path $env:TEMP 'FrontCraft-missing-cache') `
    -PlaywrightPath (Join-Path $env:TEMP 'FrontCraft-missing-playwright') `
    -Chrome (Join-Path $env:TEMP 'FrontCraft-missing-chrome')
Assert-Equal 'blocked' $full.result 'Missing full-mode paths should block preflight'
foreach ($id in 'npm-cache', 'playwright', 'chrome') {
    $check = $full.checks | Where-Object id -eq $id
    Assert-Equal 'blocked' $check.status "Missing $id should be reported as blocked"
}
Assert-Equal 'passed' (($full.checks | Where-Object id -eq 'python').status) 'Independent quick tools should still be checked'

$fixtureRoot = Join-Path $env:TEMP 'FrontCraft offline preflight fixtures'
$cachePath = Join-Path $fixtureRoot 'npm cache'
$playwrightPath = Join-Path $fixtureRoot 'playwright package'
$chromePath = Join-Path $fixtureRoot 'Google Chrome/chrome.exe'
New-Item -ItemType Directory -Path $cachePath, $playwrightPath, (Split-Path $chromePath -Parent) -Force | Out-Null
Set-Content -LiteralPath (Join-Path $playwrightPath 'package.json') -Value '{}' -Encoding utf8
Set-Content -LiteralPath $chromePath -Value 'fixture' -Encoding utf8
$validPaths = Get-OfflineEnvironmentReport -Full -NpmCache $cachePath -PlaywrightPath $playwrightPath -Chrome $chromePath
foreach ($id in 'npm-cache', 'playwright', 'chrome') {
    Assert-Equal 'passed' (($validPaths.checks | Where-Object id -eq $id).status) "Existing $id path should pass, including spaces"
}

$originalPath = $env:PATH
try {
    $env:PATH = $fixtureRoot
    $missingTools = Get-OfflineEnvironmentReport
} finally {
    $env:PATH = $originalPath
}
Assert-Equal 'blocked' $missingTools.result 'Missing command-line tools should block quick preflight'
foreach ($id in 'python', 'npm') {
    Assert-Equal 'blocked' (($missingTools.checks | Where-Object id -eq $id).status) "Missing $id should be reported as blocked"
}

$pwsh = (Get-Command pwsh.exe -CommandType Application | Select-Object -First 1).Source
try {
    Invoke-OfflineChecked -Command $pwsh -Arguments @('-NoProfile', '-Command', 'exit 17') -Stage 'test-child'
    throw 'A non-zero child process should fail the stage'
} catch {
    Assert-Equal $true ($_.Exception.Message.Contains("stage 'test-child'") -and $_.Exception.Message.Contains('exit code 17')) `
        'Child failures should report stage and exit code'
    Assert-Equal $false ($_.Exception.Message.Contains($pwsh)) 'Failure summary should not expose the local executable path'
}

Write-Output 'PASS offline environment preflight tests'
