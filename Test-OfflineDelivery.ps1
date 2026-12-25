#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$NpmCache,
    [string]$PlaywrightPath,
    [string]$Chrome,
    [ValidateSet('workbench','python','public','evaluation','reviews','ticket')]
    [string[]]$Only
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$toolArguments = @()
if ($NpmCache) { $toolArguments += '--npm-cache', ([IO.Path]::GetFullPath($NpmCache, $PWD.Path)) }
if ($PlaywrightPath) { $toolArguments += '--playwright-path', ([IO.Path]::GetFullPath($PlaywrightPath, $PWD.Path)) }
if ($Chrome) { $toolArguments += '--chrome', ([IO.Path]::GetFullPath($Chrome, $PWD.Path)) }
foreach ($group in $Only) { $toolArguments += '--only', $group }

Push-Location -LiteralPath (Join-Path $PSScriptRoot 'frontcraft')
try {
    & $python -X utf8 -m runner.offline_delivery @toolArguments
    $exitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $exitCode
