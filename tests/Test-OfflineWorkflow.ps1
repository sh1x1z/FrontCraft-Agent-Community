#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$Workflow = (Join-Path $PSScriptRoot '..\.github\workflows\offline-regression.yml')
)

$ErrorActionPreference = 'Stop'

function Assert-WorkflowPolicy([string]$Content, [string]$Label = 'workflow') {
    if ($Content -notmatch '(?m)^  push:\s*\r?\n    branches:\s*\[main\]\s*$') {
        throw "$Label must run push checks on main"
    }
    if ($Content -notmatch '(?m)^  pull_request:\s*\r?\n    branches:\s*\[main\]\s*$') {
        throw "$Label must run pull request checks on main"
    }
    if ($Content -notmatch '(?m)^  workflow_dispatch:\s*$') {
        throw "$Label must support an explicit manual run"
    }
    if (($Content -notmatch '(?m)^    runs-on:\s+windows-latest\s*$') -or
            ($Content -notmatch '(?m)^    timeout-minutes:\s+15\s*$')) {
        throw "$Label must retain the reviewed Windows runner and 15-minute timeout"
    }
    if ($Content -notmatch '(?m)^permissions:\s*\r?\n\s+contents:\s+read\s*$') {
        throw "$Label must grant only read access to repository contents"
    }
    if ($Content -notmatch '(?m)^\s+if \(\$env:DEEPSEEK_API_KEY -or \$env:DASHSCOPE_API_KEY\)\s*\{') {
        throw "$Label must reject DeepSeek and DashScope API keys in the runner environment"
    }
    if ($Content -match '(?im)(api\.deepseek\.com|deepseek\.com|Authorization:\s*Bearer|secrets\.)') {
        throw "$Label contains a supplier endpoint or secret injection"
    }
    if ($Content -match '(?im)^\s*(continue-on-error|allow-failure):\s*true\s*$') {
        throw "$Label must not hide a failed offline check"
    }
    foreach ($required in @(
        'pwsh -NoProfile -File tests/Test-OfflineEnvironment.ps1',
        'pwsh -NoProfile -File tests/Test-RepositoryHygiene.ps1',
        'pwsh -NoProfile -File tests/Test-CandidateConsistency.ps1',
        'python -m unittest discover -s tests -q',
        'npm.cmd --prefix frontcraft/apps/workbench run build'
    )) {
        if ($Content -notlike "*$required*") { throw "$Label is missing required offline check: $required" }
    }
}

function Assert-PolicyRejects([string]$Content, [string]$Label) {
    try {
        Assert-WorkflowPolicy $Content $Label
    } catch {
        return
    }
    throw "$Label should have been rejected"
}

$content = Get-Content -LiteralPath (Resolve-Path -LiteralPath $Workflow) -Raw
Assert-WorkflowPolicy $content
$offlineLauncher = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Start-OfflineWorkbench.ps1') -Raw
if ($offlineLauncher -notmatch '\$env:DEEPSEEK_API_KEY = \$null' -or
    $offlineLauncher -notmatch '\$env:DASHSCOPE_API_KEY = \$null') {
    throw 'Offline launcher must clear both provider credentials before starting the demo'
}

Assert-PolicyRejects ($content -replace 'contents:\s+read', 'contents: write') 'write-permission fixture'
Assert-PolicyRejects ($content + "`n          token: `${{ secrets.DEEPSEEK_API_KEY }}") 'secret-injection fixture'
Assert-PolicyRejects ($content -replace 'pwsh -NoProfile -File tests/Test-OfflineEnvironment.ps1', '') 'missing-preflight fixture'
Assert-PolicyRejects ($content -replace 'pwsh -NoProfile -File tests/Test-CandidateConsistency.ps1', '') 'missing-candidate-consistency fixture'
Assert-PolicyRejects ($content + "`n          endpoint: https://api.deepseek.com") 'supplier-endpoint fixture'
Assert-PolicyRejects ($content -replace '\$env:DASHSCOPE_API_KEY', '$env:OTHER_SECRET') 'missing-dashscope-key fixture'
Assert-PolicyRejects ($content -replace '(?m)^  push:\s*\r?\n    branches:\s*\[main\]\s*\r?\n', '') 'missing-push-trigger fixture'
Assert-PolicyRejects ($content -replace '(?m)^  workflow_dispatch:\s*\r?\n', '') 'missing-manual-trigger fixture'
Assert-PolicyRejects ($content -replace '(?m)^    timeout-minutes:\s+15\s*$', '    timeout-minutes: 30') 'unreviewed-timeout fixture'
Assert-PolicyRejects ($content + "`n      continue-on-error: true") 'masked-failure fixture'

Write-Output 'PASS offline workflow policy audit'
