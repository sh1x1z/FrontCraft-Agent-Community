#requires -Version 7.0
[CmdletBinding(DefaultParameterSetName = 'Baseline')]
param(
    [string]$NpmCache,
    [string]$PlaywrightPath = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright",
    [string]$Chrome = "$env:ProgramFiles/Google/Chrome/Application/chrome.exe",
    [Parameter(ParameterSetName = 'Baseline')]
    [string]$Case,
    [Parameter(Mandatory, ParameterSetName = 'Extended')]
    [ValidateSet('extended')]
    [string]$Suite
)

$ErrorActionPreference = 'Stop'
if (!$Suite -and $Case -ne 'ambiguous-status' -and !$NpmCache -and (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    $NpmCache = npm.cmd --offline config get cache
    if ($LASTEXITCODE -ne 0) { throw 'Cannot determine npm cache. Supply -NpmCache.' }
}
if (!$NpmCache) { $NpmCache = "$HOME/.npm-cache" }

# Pass only the local toolchain environment, not model keys or proxy settings.
$start = [Diagnostics.ProcessStartInfo]::new((Get-Command python.exe).Source)
$start.WorkingDirectory = Join-Path $PSScriptRoot 'frontcraft'
$start.UseShellExecute = $false
$start.CreateNoWindow = $true
$start.RedirectStandardOutput = $true
$start.RedirectStandardError = $true
$start.Environment.Clear()
foreach ($name in 'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','ProgramFiles','SystemDrive') {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($value) { $start.Environment[$name] = $value }
}
$start.Environment['npm_config_offline'] = 'true'
$start.Environment['npm_config_update_notifier'] = 'false'
foreach ($arg in '-m','evals.offline_cli','--npm-cache',([IO.Path]::GetFullPath($NpmCache, $PWD.Path)),
         '--playwright-path',([IO.Path]::GetFullPath($PlaywrightPath, $PWD.Path)),
         '--chrome',([IO.Path]::GetFullPath($Chrome, $PWD.Path))) {
    $start.ArgumentList.Add($arg)
}
if ($PSBoundParameters.ContainsKey('Case')) { $start.ArgumentList.Add('--case'); $start.ArgumentList.Add($Case) }
if ($Suite) { $start.ArgumentList.Add('--suite'); $start.ArgumentList.Add('extended') }
$process = [Diagnostics.Process]::Start($start)
try {
    $errors = $process.StandardError.ReadToEndAsync()
    while ($null -ne ($line = $process.StandardOutput.ReadLine())) { Write-Output $line }
    $process.WaitForExit()
    $diagnostics = $errors.GetAwaiter().GetResult()
    if ($diagnostics) { [Console]::Error.Write($diagnostics) }
    exit $process.ExitCode
} finally {
    $process.Dispose()
}
