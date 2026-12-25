#requires -Version 7.0
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$hygiene = Join-Path $root 'Test-RepositoryHygiene.ps1'

function New-Fixture([string]$Name) {
    $path = Join-Path $env:TEMP ("frontcraft-hygiene-{0}-{1}" -f $Name, [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $path -Force | Out-Null
    & git -C $path init --quiet
    if ($LASTEXITCODE -ne 0) { throw 'git init failed' }
    return $path
}

function Invoke-Hygiene([string]$Path) {
    $output = & pwsh -NoProfile -File $hygiene -Root $Path 2>&1
    [pscustomobject]@{ Code = $LASTEXITCODE; Output = ($output -join "`n") }
}

function Add-Tracked([string]$Path, [string]$Name, [string]$Content) {
    Set-Content -LiteralPath (Join-Path $Path $Name) -Value $Content -Encoding utf8
    & git -C $Path add -- $Name
    if ($LASTEXITCODE -ne 0) { throw "git add failed for $Name" }
}

$safe = New-Fixture 'safe'
$unsafeValue = New-Fixture 'value'
$unsafeName = New-Fixture 'name'
try {
    $keyNames = @('DEEPSEEK_API_KEY', 'DASHSCOPE_API_KEY')
    Add-Tracked $safe '.env.example' (($keyNames | ForEach-Object { "# $_=" }) -join "`r`n")
    Add-Tracked $safe 'settings.ps1' '$env:DEEPSEEK_API_KEY = $env:DEEPSEEK_API_KEY'
    $safeResult = Invoke-Hygiene $safe
    if ($safeResult.Code -ne 0 -or $safeResult.Output -notmatch 'no credential values printed') {
        throw "Variable names must not be reported as credential values: $($safeResult.Output)"
    }

    $secretValue = '0123456789' * 3
    foreach ($file in 'settings.ps1', 'settings.psm1', 'settings.mjs') {
        Add-Tracked $unsafeValue $file ('api_key = "{0}"' -f $secretValue)
    }
    Add-Tracked $unsafeValue '.env.example' ('# {0}={1}' -f $keyNames[1], $secretValue)
    $valueResult = Invoke-Hygiene $unsafeValue
    if ($valueResult.Code -eq 0 -or $valueResult.Output -notmatch 'possible hard-coded credential values') {
        throw 'A long hard-coded credential value must be rejected'
    }
    if ($valueResult.Output -match '012345678901234567890123456789') {
        throw 'Credential values must never be printed'
    }
    foreach ($file in 'settings.ps1', 'settings.psm1', 'settings.mjs', '.env.example') {
        if (!$valueResult.Output.Contains($file)) { throw "Missing value detection for $file" }
    }

    Add-Tracked $unsafeName 'id_rsa' 'not a real key'
    $localFiles = @('runtime.sqlite3', 'app.db-wal', 'result.zip', 'server.log', '.npmrc',
                    'FrontCraft-Agent-trial-report-2000-01-01.md')
    foreach ($file in $localFiles) { Add-Tracked $unsafeName $file 'fixture' }
    $nameResult = Invoke-Hygiene $unsafeName
    if ($nameResult.Code -eq 0 -or $nameResult.Output -notmatch 'forbidden tracked file names') {
        throw 'Private-key file names must be rejected'
    }
    foreach ($file in $localFiles) {
        if (!$nameResult.Output.Contains($file)) { throw "Tracked local artifact not rejected: $file" }
    }
} finally {
    Remove-Item -LiteralPath $safe, $unsafeValue, $unsafeName -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Output 'PASS repository hygiene regression tests'
