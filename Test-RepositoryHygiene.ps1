#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$Root = $PSScriptRoot
)

$ErrorActionPreference = 'Stop'
$rootPath = (Resolve-Path -LiteralPath $Root).Path
Push-Location -LiteralPath $rootPath
try {

function Fail([string]$Message) {
    throw "Repository hygiene failed: $Message"
}

$tracked = @(git -c core.quotepath=false ls-files)
if ($LASTEXITCODE -ne 0) { Fail 'cannot enumerate tracked files' }

$forbiddenName = '(^|[\\/])(?:\.env(?:\..*)?|.*\.(?:pem|key|p12|pfx|crt|cer)|id_ed25519.*|id_rsa.*)$'
$localArtifact = '(^|/)(?:\.npmrc|.*\.(?:sqlite\d*|db)(?:-.*)?|.*\.(?:zip|log)|FrontCraft-Agent-trial-report-.*\.md)$'
$nameHits = @($tracked | Where-Object {
    $_ -match $localArtifact -or ($_ -match $forbiddenName -and $_ -notmatch '(^|[\\/])\.env\.example$')
})
if ($nameHits.Count -gt 0) {
    Fail ('forbidden tracked file names: ' + ($nameHits -join ', '))
}

$textExtensions = @('.cjs', '.js', '.json', '.md', '.mjs', '.ps1', '.psm1', '.py', '.ts', '.toml', '.txt', '.vue', '.yml', '.yaml')
$secretFieldPattern = '(?:' + 'api[_-]?key|access[_-]?token|client[_-]?secret|password' + ')'
$quotedSecretPattern = '["''][^"'']{20,}["'']'
$literalSecret = '(?im)' + $secretFieldPattern + '\s*[:=]\s*' + $quotedSecretPattern
$valueHits = @()
foreach ($relativePath in $tracked) {
    $extension = [IO.Path]::GetExtension($relativePath).ToLowerInvariant()
    $isExample = [IO.Path]::GetFileName($relativePath) -eq '.env.example'
    if (!$isExample -and $textExtensions -notcontains $extension) { continue }
    try {
        $content = [IO.File]::ReadAllText((Join-Path $PWD $relativePath), [Text.Encoding]::UTF8)
    } catch [IO.IOException] {
        Fail "cannot read tracked text file: $relativePath"
    }
    if ($content -match $literalSecret -or
        ($isExample -and $content -match '(?im)(?:DEEPSEEK|DASHSCOPE)_API_KEY[ \t]*=[ \t]*\S')) {
        $valueHits += $relativePath
    }
}
if ($valueHits.Count -gt 0) {
    Fail ('possible hard-coded credential values in: ' + ($valueHits -join ', '))
}

Write-Output ('Repository hygiene passed: {0} tracked files checked; no credential values printed.' -f $tracked.Count)
} finally {
    Pop-Location
}
