#requires -Version 7.0
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$tracked = @(git -C $root ls-files '*.md')
if ($LASTEXITCODE -ne 0) { throw 'Cannot enumerate Markdown files' }

$broken = [System.Collections.Generic.List[string]]::new()
foreach ($relative in $tracked) {
    $file = Join-Path $root $relative
    $base = Split-Path -Parent $file
    $content = Get-Content -LiteralPath $file -Raw
    foreach ($match in [regex]::Matches($content, '\]\(([^)]+)\)')) {
        $target = $match.Groups[1].Value
        if ($target -match '^(https?://|mailto:|#)') { continue }
        $path = ($target -split '#', 2)[0]
        if (!$path) { continue }
        try { $resolved = [IO.Path]::GetFullPath((Join-Path $base $path)) } catch { $resolved = '' }
        if (!$resolved -or !(Test-Path -LiteralPath $resolved)) {
            $broken.Add("$relative -> $target")
        }
    }
}
if ($broken.Count) { throw ('Broken relative documentation links: ' + ($broken -join '; ')) }

$required = @(
    'Test-OfflineDeveloper.ps1', 'Test-TicketCopyTrial.ps1', 'Test-RepositoryHygiene.ps1',
    'Test-OfflineCleanCheckout.ps1', 'tests/Test-CleanCheckout.ps1',
    'tests/Test-OfflineEnvironment.ps1', 'tests/Test-OfflineWorkflow.ps1',
    'tests/Test-RepositoryHygiene.ps1', 'tests/Test-CandidateConsistency.ps1',
    'frontcraft/apps/workbench/package-lock.json'
)
foreach ($relative in $required) {
    if (!(Test-Path -LiteralPath (Join-Path $root $relative))) {
        throw "Required documented entry is missing: $relative"
    }
}

$demoPath = Join-Path $root 'frontcraft/docs/m5-public-demo.md'
$guidePath = Join-Path $root 'frontcraft/docs/m5-ticket-model-guide.md'
$componentPath = Join-Path $root 'frontcraft/apps/workbench/src/ExternalContract.vue'
$attributePath = Join-Path $root 'frontcraft/apps/workbench/src/TicketAttributes.vue'
$demo = Get-Content -LiteralPath $demoPath -Raw -Encoding utf8
$guide = Get-Content -LiteralPath $guidePath -Raw -Encoding utf8
$component = Get-Content -LiteralPath $componentPath -Raw -Encoding utf8
$component += Get-Content -LiteralPath $attributePath -Raw -Encoding utf8
foreach ($phrase in @('工单管理示例', '确认并生成 B 预览', '查看修改效果', '查看原版', '按属性生成提案', '确认并保存版本')) {
    if (!$demo.Contains($phrase, [StringComparison]::Ordinal) -or
            !$guide.Contains($phrase, [StringComparison]::Ordinal) -or
            !$component.Contains($phrase, [StringComparison]::Ordinal)) {
        throw "Ticket designer manual must match the workbench label: $phrase"
    }
}
foreach ($phrase in @('最近一次合成工单交付', '恢复交付')) {
    if (!$demo.Contains($phrase, [StringComparison]::Ordinal) -or
            !$component.Contains($phrase, [StringComparison]::Ordinal)) {
        throw "Ticket recovery manual must match the workbench label: $phrase"
    }
}

Write-Output "PASS documentation links and entrypoints ($($tracked.Count) Markdown files)"
