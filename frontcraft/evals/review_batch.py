"""Run the fixed synthetic review CLIs and index their local evidence."""

import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp

from evals import review_runtime as runtime


OUTPUT = runtime.ROOT / 'artifacts/review-batches'
CASES = (
    ('observation_review', 'observation-status'),
    ('exhibit_review', 'exhibit-pagination'),
    ('specimen_review', 'specimen-detail'),
    ('note_review', '04'),
    ('seed_lot_review', 'seed-lot-migration'),
    ('revision_zip_review', 'revision-zip'),
)
CASE_EXIT_CODES = {'passed': 0, 'failed': 1, 'blocked': 1}


def case_result(evidence, case_id, exit_code):
    report = json.loads((evidence / 'report.json').read_text(encoding='utf-8'))
    if (not isinstance(report, dict) or report.get('source') != 'synthetic-review-drill'
            or report.get('caseId') != case_id or report.get('modelCalls') != 0):
        raise ValueError('Unexpected review report identity.')
    result = report.get('result')
    if result not in ('passed', 'failed', 'blocked') or CASE_EXIT_CODES[result] != exit_code:
        raise ValueError('Review result does not match the process exit code.')
    if not (evidence / 'report.md').is_file():
        raise ValueError('Review Markdown report is missing.')
    return result


def run_case(output, module, case_id, tool_args, environment):
    evidence = output / module
    item = {'caseId': case_id, 'module': f'evals.{module}', 'exitCode': None}
    command = [sys.executable, '-m', item['module'], *tool_args, '--output-dir', str(evidence)]
    try:
        item['exitCode'] = runtime.run_logged(command, runtime.ROOT, environment, output, module, timeout=None)
        item['result'] = case_result(evidence, case_id, item['exitCode'])
    except (OSError, ValueError) as exc:
        item.update(result='error', error=str(exc))

    for key, path in (('evidenceDir', evidence), ('report', evidence / 'report.md'),
                      ('reportJson', evidence / 'report.json'), ('stdout', output / f'{module}.stdout.txt'),
                      ('stderr', output / f'{module}.stderr.txt')):
        if path.exists():
            item[key] = path.relative_to(output).as_posix()
    return item


def write_report(output, summary):
    runtime.write_json(output / 'summary.json', summary)
    counts = summary['counts']
    lines = ['# 六题合成评审批次', '', f"批次结果：**{summary['result']}** · 模型调用：0", '',
             f"通过 {counts['passed']} / {len(summary['cases'])}；失败 {counts['failed']}；"
             f"阻塞 {counts['blocked']}；执行错误 {counts['error']}。", '',
             '仅为合成演练，不计入保留集或真实模型 A/B/C 指标。', '',
             '[结构化汇总](summary.json)', '',
             '| 题序 | 评审 | 结果 | 退出码 | 证据 |', '|---|---|---|---:|---|']
    for index, item in enumerate(summary['cases'], start=1):
        links = ' · '.join(f'[{label}]({item[key]})' for key, label in (
            ('report', '报告'), ('reportJson', 'JSON'), ('evidenceDir', '目录'),
            ('stdout', 'stdout'), ('stderr', 'stderr')) if key in item) or '—'
        exit_code = item['exitCode'] if item['exitCode'] is not None else '—'
        lines.append(f"| {index:02} | `{item['caseId']}` | {item['result']} | {exit_code} | {links} |")
    errors = [f"- `{item['caseId']}`: {item['error']}" for item in summary['cases'] if 'error' in item]
    if errors:
        lines.extend(['', '## 执行错误', '', *errors])
    (output / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    runtime.add_tool_arguments(parser)
    args = parser.parse_args(argv)
    tool_args = ('--npm-cache', str(args.npm_cache.resolve()), '--playwright-path',
                 str(args.playwright_path.resolve()), '--chrome', str(args.chrome.resolve()))
    OUTPUT.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix='review-batch-', dir=OUTPUT))
    environment = {name: value for name in runtime.TOOL_ENV if (value := os.environ.get(name))}
    environment.update(PYTHONUTF8='1', npm_config_offline='true', npm_config_update_notifier='false')
    print(f'Evidence: {output}', flush=True)
    cases = []
    for module, case_id in CASES:
        item = run_case(output, module, case_id, tool_args, environment)
        cases.append(item)
        print(f"[{len(cases)}/{len(CASES)}] {module}: {item['result']}", flush=True)
    counts = {result: sum(item['result'] == result for item in cases) for result in (*CASE_EXIT_CODES, 'error')}
    if counts['failed'] or counts['error']:
        result = 'failed'
    else:
        result = 'blocked' if counts['blocked'] else 'passed'
    write_report(output, {'source': 'synthetic-review-batch', 'result': result, 'modelCalls': 0,
                          'counts': counts, 'cases': cases})
    print(f'Report: {output / "report.md"}', flush=True)
    return 0 if result == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
