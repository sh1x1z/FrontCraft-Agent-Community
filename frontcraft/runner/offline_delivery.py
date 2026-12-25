"""Run the repository's fixed offline acceptance groups without changing their metrics."""

import argparse
import hashlib
import os
from datetime import datetime
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp

from evals.review_runtime import add_tool_arguments, run_logged
from runner.offline_delivery_evidence import batch_root, conclusion, index_batch
from runner.release_checks import Blocked, write_json
from runner.release_preflight import ROOT, build_workbench, require_browser_tools
from runner.ticket_delivery_acceptance import TOOL_ENV


GROUPS = ('workbench', 'python', 'public', 'evaluation', 'reviews', 'ticket')
MODULES = {'public': ('runner.release_preflight', '--public'), 'evaluation': ('evals.offline_cli',),
           'reviews': ('evals.review_batch',), 'ticket': ('runner.ticket_delivery_acceptance',)}
EXIT_CODES = {'passed': 0, 'failed': 1, 'blocked': 2, 'partial': 3}
ARTIFACTS = ROOT / 'artifacts/local-delivery'


def git_identity():
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT, timeout=10).decode('utf-8').strip()
    changes = git('status', '--porcelain')
    return {'head': git('rev-parse', 'HEAD'), 'dirty': bool(changes), 'changes': changes.splitlines()}


def tool_environment(tools):
    _, playwright, chrome = tools
    env = {name: os.environ[name] for name in TOOL_ENV if name in os.environ}
    env.update(PYTHONUTF8='1', PYTHON_EXE=sys.executable, PW_LOCAL=str(playwright), FRONTCRAFT_CHROME=str(chrome),
               npm_config_offline='true', npm_config_update_notifier='false')
    return env


def workbench_group(output, tools, env):
    cache, _, _ = tools
    require_browser_tools(*tools)
    with TemporaryDirectory(prefix='frontcraft-delivery-workbench-') as temporary:
        try:
            workbench = build_workbench(Path(temporary), cache, env=env)
        except RuntimeError as error:
            if 'ENOTCACHED' in str(error):
                raise Blocked(str(error)) from error
            raise
        entry_digest = hashlib.sha256((workbench / 'dist/index.html').read_bytes()).hexdigest()
        web_env = {**env, 'FRONTCRAFT_WORKBENCH_DIST': str(workbench / 'dist'),
                   'FRONTCRAFT_EXTERNAL_EVIDENCE': str(output / 'browser')}
        code = run_logged(['node', 'tests/external_contract_browser.cjs'], ROOT, web_env, output, 'workbench', 90)
    return {'result': 'passed' if code == 0 else 'failed', 'exitCode': code, 'productionBuild': 'passed',
            'indexSha256': entry_digest}


def run_group(group, output, tools, env, identity):
    if group == 'workbench':
        return workbench_group(output, tools, env)
    if group == 'python':
        code = run_logged([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'], ROOT, env, output, group, None)
        return {'result': 'passed' if code == 0 else 'failed', 'exitCode': code}
    tool_args = [arg for option, path in zip(('--npm-cache', '--playwright-path', '--chrome'), tools, strict=True)
                 for arg in (option, str(path))]
    if group == 'ticket':
        tool_args.extend(('--output', str(output / 'ticket')))
    module, *options = MODULES[group]
    base = batch_root(group, ROOT, output)
    prior = set(base.iterdir()) if base.is_dir() else set()
    code = run_logged([sys.executable, '-m', module, *options, *tool_args], ROOT, env, output, group, None)
    item = {'exitCode': code, 'result': 'failed'}
    try:
        trace = (output / f'{group}.stdout.txt').read_text(encoding='utf-8')
        item.update(index_batch(group, trace, ROOT, output, prior, identity, code))
    except (OSError, ValueError, TypeError, KeyError) as error:
        item['reason'] = str(error)
    return item


def write_index(output, report):
    write_json(output / 'index.json', report)
    lines = ['# 本地离线验收', '', f"**{report['result']}** · `{report['head']}` · dirty={report['dirty']}", '',
             '公开 14 项与评测分母仍以各组报告为准；这里仅汇总执行状态。', '',
             '| 组 | 状态 | 子进程退出码 | 日志 | 批次 |', '| --- | --- | --- | --- | --- |']
    for group, item in report['groups'].items():
        logs = ' · '.join(f'[{name}]({name})' for name in item['logs']) or '—'
        code = item['exitCode'] if item['exitCode'] is not None else '—'
        batch = item.get('batch', '—')
        if 'evidence' in item:
            relative = os.path.relpath(ROOT / item['evidence'], output).replace(os.sep, '/')
            batch = f'[{batch}]({relative}/)'
        lines.append(f"| {group} | {item['result']} | {code} | {logs} | {batch} |")
    if not report['checkoutStable']:
        lines.extend(('', '检出在运行期间发生变化或无法复核，本次不能记为通过。'))
    for group, item in report['groups'].items():
        if 'reason' in item:
            lines.extend(('', f"- {group}: {item['reason'].splitlines()[0]}"))
    (output / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def run_delivery(output, tools, selected):
    identity = git_identity()
    report = {**identity, 'modelCalls': 0, 'started': datetime.now().astimezone().isoformat(), 'groups': {}}
    env = tool_environment(tools)
    for group in GROUPS:
        item = {'result': 'not_run', 'exitCode': None}
        if group in selected:
            print(f'{group} starting', flush=True)
            try:
                item = run_group(group, output, tools, env, identity)
            except (Blocked, subprocess.TimeoutExpired) as error:
                item.update(result='blocked', reason=str(error))
            except (OSError, AssertionError, RuntimeError) as error:
                item.update(result='failed', reason=str(error))
            print(f"{group} {item['result']}", flush=True)
        item['logs'] = [path.name for path in sorted(output.glob(f'{group}.*.txt'))]
        report['groups'][group] = item
    try:
        report['checkoutStable'] = git_identity() == identity
    except (OSError, subprocess.SubprocessError) as error:
        report['checkoutStable'] = False
        report['checkoutError'] = str(error)
    report['result'] = (conclusion(item['result'] for item in report['groups'].values())
                        if report['checkoutStable'] else 'failed')
    report['exitCode'] = EXIT_CODES[report['result']]
    write_index(output, report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_tool_arguments(parser)
    parser.add_argument('--only', action='append', choices=GROUPS, help='Repeat for explicit partial runs')
    args = parser.parse_args(argv)
    tools = tuple(path.resolve() for path in (args.npm_cache, args.playwright_path, args.chrome))
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(dir=ARTIFACTS, prefix='delivery-'))
    print(f'Evidence: {output}', flush=True)
    report = run_delivery(output, tools, set(args.only or GROUPS))
    print(f"Overall: {report['result']} (exit {report['exitCode']})", flush=True)
    return report['exitCode']


if __name__ == '__main__':
    raise SystemExit(main())
