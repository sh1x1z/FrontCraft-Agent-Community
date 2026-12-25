function Add-EnvironmentCheck {
    param(
        [Parameter(Mandatory)][AllowEmptyCollection()][System.Collections.Generic.List[object]]$Checks,
        [Parameter(Mandatory)][string]$Id,
        [Parameter(Mandatory)][bool]$Available,
        [Parameter(Mandatory)][string]$AvailableDetail,
        [Parameter(Mandatory)][string]$MissingDetail
    )

    $Checks.Add(@{
        id = $Id
        status = if ($Available) { 'passed' } else { 'blocked' }
        detail = if ($Available) { $AvailableDetail } else { $MissingDetail }
    })
}

function Get-OfflineEnvironmentReport {
    [CmdletBinding()]
    param(
        [switch]$Full,
        [string]$NpmCache,
        [string]$PlaywrightPath,
        [string]$Chrome
    )

    $checks = [System.Collections.Generic.List[object]]::new()
    Add-EnvironmentCheck -Checks $checks -Id 'powershell' -Available ($PSVersionTable.PSVersion.Major -ge 7) `
        -AvailableDetail "PowerShell $($PSVersionTable.PSVersion.Major) detected" `
        -MissingDetail 'PowerShell 7 or newer is required'

    foreach ($tool in @(@{ Id = 'python'; Name = 'python.exe' }, @{ Id = 'npm'; Name = 'npm.cmd' })) {
        $command = Get-Command $tool.Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        Add-EnvironmentCheck -Checks $checks -Id $tool.Id -Available ($null -ne $command) `
            -AvailableDetail "$($tool.Name) is available" -MissingDetail "$($tool.Name) was not found on PATH"
    }

    if ($Full) {
        foreach ($tool in @(@{ Id = 'node'; Name = 'node.exe' }, @{ Id = 'docker'; Name = 'docker.exe' })) {
            $command = Get-Command $tool.Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            Add-EnvironmentCheck -Checks $checks -Id $tool.Id -Available ($null -ne $command) `
                -AvailableDetail "$($tool.Name) is available" -MissingDetail "$($tool.Name) was not found on PATH"
        }

        if (!$NpmCache) {
            $npm = Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($npm) {
                $NpmCache = (& $npm.Source --offline config get cache 2>$null | Select-Object -Last 1)
                if ($LASTEXITCODE -ne 0) { $NpmCache = '' }
            }
        }
        $cacheExists = $NpmCache -and (Test-Path -LiteralPath $NpmCache -PathType Container)
        Add-EnvironmentCheck -Checks $checks -Id 'npm-cache' -Available $cacheExists `
            -AvailableDetail 'npm cache directory is available' `
            -MissingDetail 'npm cache directory is unavailable; pass -NpmCache to an existing offline cache'

        if (!$PlaywrightPath) {
            $PlaywrightPath = Join-Path $HOME '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'
        }
        $playwrightManifest = if ($PlaywrightPath) { Join-Path $PlaywrightPath 'package.json' } else { '' }
        $playwrightExists = $playwrightManifest -and (Test-Path -LiteralPath $playwrightManifest -PathType Leaf)
        Add-EnvironmentCheck -Checks $checks -Id 'playwright' -Available $playwrightExists `
            -AvailableDetail 'Playwright package is available' `
            -MissingDetail 'Playwright package was not found; pass -PlaywrightPath to its installed package directory'

        if (!$Chrome -and $env:ProgramFiles) {
            $Chrome = Join-Path $env:ProgramFiles 'Google/Chrome/Application/chrome.exe'
        }
        $chromeExists = $Chrome -and (Test-Path -LiteralPath $Chrome -PathType Leaf)
        Add-EnvironmentCheck -Checks $checks -Id 'chrome' -Available $chromeExists `
            -AvailableDetail 'Chrome executable is available' `
            -MissingDetail 'Chrome executable was not found; pass -Chrome to its executable path'
    }

    $items = @($checks.ToArray())
    return @{
        result = if (@($items | Where-Object status -eq 'blocked').Count -gt 0) { 'blocked' } else { 'passed' }
        mode = if ($Full) { 'full' } else { 'quick' }
        checks = $items
    }
}

function Invoke-OfflineChecked {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Command,
        [Parameter(Mandatory)][string[]]$Arguments,
        [Parameter(Mandatory)][string]$Stage
    )

    Write-Output "Starting offline stage '$Stage'."
    try {
        & $Command @Arguments
        $exitCode = $LASTEXITCODE
    } catch {
        throw "Offline stage '$Stage' could not start its required command."
    }
    if ($exitCode -ne 0) {
        throw "Offline stage '$Stage' failed with exit code $exitCode."
    }
}

Export-ModuleMember -Function Get-OfflineEnvironmentReport, Invoke-OfflineChecked
