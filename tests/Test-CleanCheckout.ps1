#requires -Version 7.0
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$runner = Join-Path $root 'Test-OfflineCleanCheckout.ps1'
$head = git -C $root rev-parse --verify HEAD
if ($LASTEXITCODE) { throw 'Cannot resolve fixture HEAD' }

function Assert-Blocked([string]$Destination, [string]$Revision, [string]$Reason) {
    $result = & pwsh -NoProfile -File $runner -Destination $Destination -ExpectedCommit $Revision -PreflightOnly 2>&1
    if ($LASTEXITCODE -eq 0 -or ($result -join ' ') -notmatch $Reason) {
        throw "Expected checkout rejection: $Reason"
    }
}

$unused = Join-Path $env:TEMP ("frontcraft-unused-" + [guid]::NewGuid().ToString('N'))
Assert-Blocked $unused ('0' * 40) 'HEAD mismatch'
Assert-Blocked $root $head 'already exists'
Assert-Blocked (Join-Path $root 'frontcraft/../nested-clean-test') $head 'outside the source tree'
if (Test-Path -LiteralPath $unused) { throw 'Rejected preflight created a directory' }
Write-Output 'PASS clean checkout guards: revision, existing destination, nested destination'
