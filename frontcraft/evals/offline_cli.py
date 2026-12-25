"""Run one fixed scenario or the full offline evaluation batch."""

import argparse
import json
import platform
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic

from evals.offline_cases import execute
from evals.offline_report import write_report
from evals.offline_runner import CASES, ROOT, run_batch
from runner.release_checks import write_json
from runner.release_preflight import NPM


OUTPUT = ROOT / 'artifacts/evaluations'


def _version(command):
    try:
        return subprocess.check_output(command, cwd=ROOT, text=True, stderr=subprocess.DEVNULL, timeout=10).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def environment(now, args):
    changes = _version(['git', 'status', '--porcelain'])
    info = {'started': now.isoformat(), 'case': args.case, 'modelCalls': 0,
            'head': _version(['git', 'rev-parse', 'HEAD']), 'dirty': bool(changes) if changes is not None else None,
            'platform': platform.platform(), 'python': platform.python_version()}
    if args.suite != 'extended' and args.case != 'ambiguous-status':
        info['node'] = _version(['node', '--version'])
        info['npm'] = _version([shutil.which(NPM) or NPM, '--offline', '--version'])
        package = args.playwright_path / 'package.json'
        if package.is_file():
            info['playwright'] = json.loads(package.read_text(encoding='utf-8')).get('version')
    return info


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('--npm-cache', '--playwright-path', '--chrome'):
        parser.add_argument(flag, type=Path, required=True)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--case', choices=CASES)
    selection.add_argument('--suite', choices=('extended',), default='baseline')
    args = parser.parse_args(argv)
    start = monotonic()
    now = datetime.now().astimezone()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(dir=OUTPUT, prefix=now.strftime('%Y%m%d-%H%M%S-')))
    print(f'Evidence: {output}', flush=True)
    info = environment(now, args)
    if args.suite == 'extended':
        info['suite'] = args.suite
    write_json(output / 'environment.json', info)
    tools = (args.npm_cache.resolve(), args.playwright_path.resolve(), args.chrome.resolve())
    results = run_batch(output, tools, execute, args.case, suite=args.suite)
    info['seconds'] = round(monotonic() - start, 3)
    info['chrome'] = sorted({item['details']['browserVersion'] for item in results
                             if item.get('details', {}).get('browserVersion')})
    probe = output / 'docker-preflight.json'
    if probe.is_file():
        info['docker'] = json.loads(probe.read_text(encoding='utf-8')).get('engineVersion')
    write_json(output / 'environment.json', info)
    write_report(output, info, results)
    print(f'Report: {output / "report.md"}', flush=True)
    return 0 if all(item['result'] == 'passed' for item in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
