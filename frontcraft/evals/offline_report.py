"""Render the original offline metrics together with their assertion evidence."""

import json
from collections import Counter
from statistics import median

from evals.offline_runner import FAULTS, case_ids
from evals.offline_summary import summarize
from runner.release_checks import write_json


def _rate(metric):
    if metric['rate'] is None:
        return 'N/A'
    return f"{metric['passed']}/{metric['denominator']} ({metric['rate']:.1%})"


def _group(source, strategy, stats, pairs):
    counts = Counter(item['result'] for _, item in pairs)
    seconds = median(item['seconds'] for _, item in pairs)
    lines = [f'## {source} / {strategy}', '',
             f"检查：passed={counts['passed']}，failed={counts['failed']}，blocked={counts['blocked']}。"
             f"共 {stats['runs']} 项，单项耗时中位数 {seconds:.3f} s（含阻塞）。", '',
             '| 指标 | 通过率 | failed | blocked | not_run |', '|---|---:|---:|---:|---:|']
    for key in ('firstBuild', 'finalBuild', 'firstTask', 'finalTask'):
        metric = stats[key]
        lines.append(f"| {key} | {_rate(metric)} | {metric['failed']} | {metric['blocked']} | {metric['not_run']} |")
    lines.extend(['', f"修复成功率：{_rate(stats['repair'])}。", '',
                  '| 场景或故障（证据） | 检查 | 构建：首次 → 最终 | 任务：首次 → 最终 | 修复轮数 | 秒 | 停止或异常原因 |',
                  '|---|---|---|---|---:|---:|---|'])
    for row, item in pairs:
        name = item['fixture'] or item['caseId']
        details = item.get('details', {})
        attempts = details.get('attempts', '—' if item['fixture'] else 0)
        reason = item.get('reason') or details.get('stopReason') or '—'
        reason = reason.splitlines()[0].replace('|', r'\|')
        lines.append(f"| [{name}]({item['evidence']}/) | {item['result']} | {row['firstBuild']} → {row['finalBuild']} "
                     f"| {row['firstTask']} → {row['finalTask']} | {attempts} | {item['seconds']:.3f} | {reason} |")
    return lines + ['']


def write_report(output, info, results):
    records = json.loads((output / 'records.json').read_text(encoding='utf-8'))
    suite = info.get('suite', 'baseline')
    summary = summarize(records, case_ids(suite))
    groups = {}
    for row, item in zip(records, results, strict=True):
        fixture = FAULTS[row['repeat'] - 1] if row['source'] == 'fault_injection' else None
        if row['caseId'] != item['caseId'] or fixture != item['fixture']:
            raise ValueError('Evaluation record and evidence mismatch')
        groups.setdefault((row['source'], row['strategy']), []).append((row, item))

    versions = '，'.join(f'{key}: {info[key]}' for key in ('platform', 'python', 'node', 'npm', 'playwright', 'chrome', 'docker')
                         if info.get(key))
    scope = '扩展套件' if suite == 'extended' else info.get('case') or '完整批次'
    lines = ['# 离线评测报告', '', f"{info['started']} · `{info['head']}` · dirty={info['dirty']}", '', versions, '',
             f"范围：{scope}；总耗时 {info['seconds']:.3f} s；模型调用 {info['modelCalls']} 次。", '',
             '阶段分母为 passed + failed，零分母为 N/A。修复分母仅含首次失败且最终构建和任务都有结论的记录。', '',
             '检查通过表示行为符合预期。故障按预期停止仍是任务失败。固定开发样例与故障夹具不能用于推断模型效果或策略增益。', '']
    if suite == 'extended':
        lines.extend(['扩展套件仅含开发回归，不是保留集；结果不与默认批次合并。', ''])
    for (source, strategy), pairs in groups.items():
        lines.extend(_group(source, strategy, summary[source][strategy], pairs))
    lines.append('详见 [运行环境](environment.json)、[指标记录](records.json)、[逐项结果与诊断](results.json) 和 [汇总](summary.json)。')
    write_json(output / 'summary.json', summary)
    (output / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
