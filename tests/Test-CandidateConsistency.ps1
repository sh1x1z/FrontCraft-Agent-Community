#requires -Version 7.0
[CmdletBinding()]
param([string]$Root = (Join-Path $PSScriptRoot '..'))

$ErrorActionPreference = 'Stop'
$rootPath = (Resolve-Path -LiteralPath $Root).Path
$releasePath = Join-Path $rootPath 'frontcraft/docs/m5-1.0-release-candidate.md'
$applicationPath = Join-Path $rootPath 'frontcraft/docs/m5-1.0-live-trial-application.md'
$guidePath = Join-Path $rootPath 'frontcraft/docs/m5-1.0-guide.md'
$outboundPath = Join-Path $rootPath 'frontcraft/docs/m5-1.0-outbound-review.md'
$capChecklistPath = Join-Path $rootPath 'frontcraft/docs/m5-1.0-single-request-cap-verification.md'
$documents = @{}
foreach ($path in @($releasePath, $applicationPath, $guidePath, $outboundPath, $capChecklistPath)) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Required candidate document is missing: $path" }
    $documents[$path] = Get-Content -LiteralPath $path -Raw -Encoding utf8
}

$required = @(
    @($releasePath, 'NO-GO'), @($releasePath, '供应商单次强制费用上限'),
    @($releasePath, '调用 **0**'), @($applicationPath, '实际请求 0 次'),
    @($releasePath, '080cb95f02fa16e48fedc0fdec9beaff00270130'),
    @($releasePath, '522/522'), @($guidePath, '522/522'), @($releasePath, 'Node **12/12**'),
    @($applicationPath, '不等于输入 token 数'), @($applicationPath, '¥0.005522'),
    @($guidePath, 'NO-GO'), @($guidePath, '真实模型调用 0 次'),
    @($guidePath, '费用估算为未知'), @($outboundPath, 'NO-GO'),
    @($outboundPath, '未发生真实外发'), @($outboundPath, '累计额度不能保证阈值跨越请求不超额'),
    @($capChecklistPath, '单个请求'), @($capChecklistPath, '当前请求仍可能超额'),
    @($capChecklistPath, '不会自动批准')
)
foreach ($entry in $required) {
    $path, $phrase = $entry
    if (!$documents[$path].Contains($phrase, [StringComparison]::Ordinal)) {
        throw "Candidate status phrase missing from $([IO.Path]::GetFileName($path)): $phrase"
    }
}

$hash = '3f106558c5cd6daf21aa956374a811e69ba6e20e4b7de9bf954eca45b4a76e00'
foreach ($path in @($applicationPath, $guidePath)) {
    if (!$documents[$path].Contains($hash, [StringComparison]::Ordinal)) {
        throw "Fixed request hash is missing from $([IO.Path]::GetFileName($path))"
    }
}
foreach ($stale in @(
        'dfcc10e94896d9850854118c5e9f20cd559a1f68',
        '507/507', '1784d5022a268fcc17a851e0e9a688f6e00c5c88', '518/518',
        '$0.0008283', '$0.00041415', '按 1737 input tokens', '一 token 不少于一字节')) {
    if (($documents.Values -join "`n").Contains($stale, [StringComparison]::Ordinal)) {
        throw "Stale or unsafe input-token estimate remains in current candidate documents: $stale"
    }
}

$handoff = Get-Content -LiteralPath (Join-Path $rootPath 'frontcraft/docs/m5-public-rc-handoff.md') -Raw -Encoding utf8
$readme = Get-Content -LiteralPath (Join-Path $rootPath 'README.md') -Raw -Encoding utf8
$changes = Get-Content -LiteralPath (Join-Path $rootPath 'CHANGELOG.md') -Raw -Encoding utf8
$publicDocs = @{
    'README.md' = $readme
    'CHANGELOG.md' = $changes
    'm5-public-rc-handoff.md' = $handoff
    'm5-1.0-guide.md' = $documents[$guidePath]
    'm5-1.0-release-candidate.md' = $documents[$releasePath]
}
$staleClaims = foreach ($name in $publicDocs.Keys) {
    foreach ($claim in @('真实自然语言端到端评测尚未运行', '百炼仅通过单次真实提案验证', '百炼尚未验证确认版交付')) {
        if ($publicDocs[$name].Contains($claim, [StringComparison]::Ordinal)) {
            "${name}: $claim"
        }
    }
}
if ($staleClaims) { throw "Stale candidate evidence: $($staleClaims -join '; ')" }

$manifest = Get-Content (Join-Path $rootPath 'frontcraft/apps/workbench/package.json') -Raw | ConvertFrom-Json
$lock = Get-Content (Join-Path $rootPath 'frontcraft/apps/workbench/package-lock.json') -Raw | ConvertFrom-Json -AsHashtable
foreach ($version in @($manifest.version, $lock.version, $lock.packages[''].version)) {
    if ($version -cne '1.0.0') { throw 'Workbench and lockfile must match Community v1.0.0' }
}
foreach ($name in $publicDocs.Keys) {
    $content = $publicDocs[$name]
    if ($name -in 'README.md','CHANGELOG.md') {
        if ($content -match 'NO-GO|尚未发布|未发布|未正式发布' -or !$content.Contains('Apache-2.0')) {
            throw "Inconsistent Community release status: $name"
        }
    } elseif (!$content.Contains('NO-GO')) {
        throw "Historical candidate decision missing: $name"
    }
    foreach ($phrase in @('v1.0.0', 'G319', '1 次固定合成', 'G376 首轮 DeepSeek：13/16 场景、19/22 回合，拒绝 2/5', 'R10 DeepSeek 复验：16/16 场景、22/22 回合，拒绝 5/5', '66/66', '--ticket-live',
            'DeepSeek G374', '百炼 R14', '确认版 ZIP', '百炼未参加公开语义评测')) {
        if (!$content.Contains($phrase, [StringComparison]::Ordinal)) {
            throw "Candidate evidence missing from ${name}: $phrase"
        }
    }
    if ($content.Contains('当前候选仍为 **NO-GO**：真实模型调用为 0') -or
        $content.Contains('| 真实模型调用次数 | 0 |')) {
        throw 'Do not report historical offline counts as cumulative real usage.'
    }
}
Write-Output 'PASS Community v1.0.0 metadata, historical NO-GO decisions, model scores and ZIP evidence'
