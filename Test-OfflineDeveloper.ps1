#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$NpmCache,
    [string]$PlaywrightPath,
    [string]$Chrome,
    [switch]$InstallLockedDependencies,
    [switch]$Full
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
Import-Module (Join-Path $PSScriptRoot 'OfflineEnvironment.psm1') -Force

$root = $PSScriptRoot
$preflight = Get-OfflineEnvironmentReport -Full:$Full -NpmCache $NpmCache `
    -PlaywrightPath $PlaywrightPath -Chrome $Chrome
foreach ($check in $preflight.checks) {
    Write-Output ('[{0}] {1}: {2}' -f $check.status.ToUpperInvariant(), $check.id, $check.detail)
}
if ($preflight.result -ne 'passed') {
    throw 'Offline environment preflight is blocked; resolve the reported prerequisites and rerun.'
}

& (Join-Path $root 'Test-RepositoryHygiene.ps1')
if ($LASTEXITCODE -ne 0) { throw 'Test-RepositoryHygiene.ps1 failed' }

Push-Location (Join-Path $root 'frontcraft')
try {
    $python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
    Invoke-OfflineChecked -Command $python -Arguments @('-m', 'unittest', 'discover', '-s', 'tests', '-q') `
        -Stage 'python-regression'
} finally {
    Pop-Location
}

$npm = (Get-Command npm.cmd -CommandType Application).Source
$prefix = Join-Path $root 'frontcraft/apps/workbench'
if ($InstallLockedDependencies) {
    $installArgs = @('--prefix', $prefix, 'ci', '--offline', '--ignore-scripts', '--no-audit', '--no-fund')
    if ($NpmCache) { $installArgs += '--cache', ([IO.Path]::GetFullPath($NpmCache, $root)) }
    Invoke-OfflineChecked -Command $npm -Arguments $installArgs -Stage 'locked-workbench-install'
}
Invoke-OfflineChecked -Command $npm -Arguments @('--prefix', $prefix, 'run', 'build') -Stage 'workbench-build'

if ($Full) {
    $releaseParameters = @{ Public = $true }
    $ticketParameters = @{}
    foreach ($name in 'NpmCache', 'PlaywrightPath', 'Chrome') {
        $value = Get-Variable -Name $name -ValueOnly
        if ($value) {
            $releaseParameters[$name] = $value
            $ticketParameters[$name] = $value
        }
    }
    & (Join-Path $root 'Test-OfflineRelease.ps1') @releaseParameters
    if ($LASTEXITCODE -ne 0) { throw 'Test-OfflineRelease.ps1 failed' }
    & (Join-Path $root 'Test-TicketCopyTrial.ps1') @ticketParameters
    if ($LASTEXITCODE -ne 0) { throw 'Test-TicketCopyTrial.ps1 failed' }
}

Write-Output ('PASS offline developer entry ({0})' -f ($(if ($Full) { 'full' } else { 'quick' })))
