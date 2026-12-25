"""Shared offline execution for trusted synthetic review cases."""

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from difflib import unified_diff
import hashlib
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, mkdtemp
from threading import Thread


ROOT = Path(__file__).resolve().parents[1]
TOOL_ENV = ('PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'TEMP', 'TMP', 'USERPROFILE',
            'HOME', 'LOCALAPPDATA', 'APPDATA', 'ProgramFiles', 'SystemDrive')


@dataclass(frozen=True)
class ReviewCase:
    case_id: str
    title: str
    output_prefix: str
    files: Path
    control: str
    mutation: tuple[str, str]
    make_api: Callable
    judge: Callable
    control_failures: tuple[str, ...]
    reference_mutation: tuple[str, str] | None = None
    judge_baseline: Callable | None = None


def paired_result(reference, control, expected_failures, *, baseline=None):
    positives = (reference,) if baseline is None else (baseline, reference)
    if any(candidate['result'] == 'blocked' for candidate in (*positives, control)):
        return 'blocked'
    accepted = all(candidate['result'] == 'passed' and not candidate['failedChecks'] for candidate in positives)
    detected = control['result'] == 'failed' and tuple(control['failedChecks']) == expected_failures
    return 'passed' if accepted and detected else 'failed'


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def run_logged(command, cwd, environment, output, name, timeout):
    with (output / f'{name}.stdout.txt').open('wb') as stdout, (output / f'{name}.stderr.txt').open('wb') as stderr:
        return subprocess.run(command, cwd=cwd, env=environment, stdout=stdout, stderr=stderr,
                              timeout=timeout, check=False).returncode


class ReviewHandler(BaseHTTPRequestHandler):
    def __init__(self, assets, api_response, requests, *args):
        self.assets = assets
        self.api_response = api_response
        self.requests = requests
        super().__init__(*args)

    def do_GET(self):
        status = 200
        if self.path in self.assets:
            content_type, contents = self.assets[self.path]
        else:
            response = self.api_response(self.path)
            if response is None:
                self.send_error(404)
                return
            status, payload = response
            content_type = 'application/json; charset=utf-8'
            contents = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(contents)))
        self.end_headers()
        self.wfile.write(contents)

    def log_request(self, code='-', size='-'):
        if self.command != 'GET' or self.path not in self.assets or code != 200:
            self.requests.append({'method': self.command, 'path': self.path, 'status': code})

    def log_message(self, format, *args):
        # Evidence is written as structured request records, not mixed into the CLI output.
        pass


def observe(case, dist, fixture, output, node, environment):
    assets = {'/': ('text/html; charset=utf-8', (dist / 'index.html').read_bytes())}
    for asset in (dist / 'assets').iterdir():
        content_type = mimetypes.guess_type(asset.name)[0] or 'application/octet-stream'
        assets[f'/assets/{asset.name}'] = (content_type, asset.read_bytes())
    requests = []
    handler = partial(ReviewHandler, assets, case.make_api(fixture), requests)
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        origin = f'http://127.0.0.1:{server.server_port}'
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            exit_code = run_logged([node, str(case.files / 'check.cjs'), origin, str(output)],
                                   ROOT, environment, output, 'browser', 45)
        finally:
            server.shutdown()
            thread.join()
            write_json(output / 'requests.json', requests)
    if exit_code:
        raise RuntimeError('Browser did not collect evidence; see browser.stderr.txt.')
    observation = json.loads((output / 'browser.stdout.txt').read_text(encoding='utf-8'))
    return {**observation, 'requests': requests}


def apply_mutation(source, mutation):
    original, replacement = mutation
    if source.count(original) != 1:
        raise RuntimeError('Expected exactly one mutation site in the trusted candidate.')
    return source.replace(original, replacement)


def build_candidates(case, work, output, report, npm, cache, environment):
    project = work / 'candidate'
    shutil.copytree(case.files / 'candidate', project)
    dependency_source = ROOT / 'apps/workbench'
    for name in ('package.json', 'package-lock.json', 'tsconfig.json'):
        shutil.copyfile(dependency_source / name, project / name)
    report['lockSha256'] = hashlib.sha256((project / 'package-lock.json').read_bytes()).hexdigest()
    if run_logged([npm, 'ci', '--offline', '--ignore-scripts', '--no-audit', '--no-fund', '--cache', str(cache)],
                  project, environment, output, 'install', 180):
        raise RuntimeError('Offline dependency installation failed; see install.stderr.txt.')
    app = project / 'src/App.vue'
    baseline_source = app.read_text(encoding='utf-8')
    source = baseline_source
    for variant, candidate in report['candidates'].items():
        evidence = output / variant
        mutation = {'reference': case.reference_mutation, case.control: case.mutation}.get(variant)
        if mutation is not None:
            source = apply_mutation(source, mutation)
            app.write_text(source, encoding='utf-8')
        if case.judge_baseline is not None and variant != 'baseline':
            delta = unified_diff(baseline_source.splitlines(keepends=True), source.splitlines(keepends=True),
                                 fromfile='baseline/src/App.vue', tofile=f'{variant}/src/App.vue')
            (evidence / 'source.diff').write_text(''.join(delta), encoding='utf-8')
        candidate['appSha256'] = hashlib.sha256(app.read_bytes()).hexdigest()
        exit_code = run_logged([npm, 'run', 'build'], project, environment, evidence, 'build', 180)
        dist = project / 'dist'
        if exit_code or not (dist / 'index.html').is_file():
            candidate['build'] = 'failed'
            report['reason'] = f'{variant} build failed; browser was not run for any candidate.'
            return False
        candidate['build'] = 'passed'
        dist.rename(work / variant)
    return True


def run_review(case, output, fixture, npm_cache, playwright, chrome):
    variants = ('reference', case.control)
    if case.judge_baseline is not None:
        variants = ('baseline', *variants)
    candidates = {variant: {'build': 'not_run', 'result': 'not_run', 'failedChecks': []} for variant in variants}
    report = {'source': 'synthetic-review-drill', 'caseId': case.case_id, 'modelCalls': 0,
              'result': 'failed', 'candidates': candidates}
    for variant in candidates:
        (output / variant).mkdir()
    node = shutil.which('node')
    npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
    environment = {name: value for name in TOOL_ENV if (value := os.environ.get(name))}
    environment.update({'PW_LOCAL': str(playwright), 'FRONTCRAFT_CHROME': str(chrome), 'npm_config_offline': 'true',
                        'npm_config_update_notifier': 'false'})
    if not (node and npm and npm_cache.is_dir() and (playwright / 'package.json').is_file() and chrome.is_file()):
        return {**report, 'result': 'blocked', 'reason': 'Need Node/npm, local npm cache, Playwright and Chrome.'}
    with TemporaryDirectory(prefix=f'frontcraft-{case.output_prefix}-review-') as temporary:
        work = Path(temporary)
        try:
            if not build_candidates(case, work, output, report, npm, npm_cache, environment):
                return report
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            return {**report, 'result': 'blocked', 'reason': str(exc)}
        for variant, candidate in candidates.items():
            evidence = output / variant
            try:
                observation = observe(case, work / variant, fixture, evidence, node, environment)
                write_json(evidence / 'observation.json', observation)
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                candidate.update(result='blocked', reason=str(exc))
                continue
            judge = case.judge_baseline if variant == 'baseline' else case.judge
            failed = judge(observation, fixture)
            candidate.update(result='failed' if failed else 'passed', failedChecks=failed,
                             browserVersion=observation['browserVersion'])
    report['result'] = paired_result(candidates['reference'], candidates[case.control], case.control_failures,
                                     baseline=candidates.get('baseline'))
    return report


def write_report(case, output, report):
    write_json(output / 'report.json', report)
    lines = [f'# {case.title}', '',
             f"对照演练：**{report['result']}** · 模型调用：0", '',
             '仅为合成演练，不计入保留集或真实模型 A/B/C 指标。', '',
             '| 候选 | 构建 | 业务判定 | 失败检查 |', '|---|---|---|---|']
    for variant, candidate in report['candidates'].items():
        failures = ', '.join(candidate['failedChecks']) or '—'
        lines.append(f"| {variant} | {candidate['build']} | {candidate['result']} | {failures} |")
    lines.extend(['', '[评审夹具与预期行](fixture.json) · [结构化报告](report.json)', ''])
    if reason := report.get('reason'):
        lines.extend([reason, ''])
    for variant, candidate in report['candidates'].items():
        lines.extend([f'## {variant}', ''])
        if reason := candidate.get('reason'):
            lines.extend([reason, ''])
        files = ('build.stdout.txt', 'build.stderr.txt', 'requests.json', 'observation.json', 'page.png',
                 'browser.stderr.txt', 'source.diff')
        screenshots = sorted(file.name for file in (output / variant).glob('step-*.png'))
        links = [f'[{name}]({variant}/{name})' for name in (*files, *screenshots)
                 if (output / variant / name).is_file()]
        lines.extend([' · '.join(links) or '未执行。', ''])
    (output / 'report.md').write_text('\n'.join(lines), encoding='utf-8')


def add_tool_arguments(parser):
    parser.add_argument('--npm-cache', type=Path, default=Path.home() / '.npm-cache')
    parser.add_argument('--playwright-path', type=Path, default=Path.home() /
                        '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')
    parser.add_argument('--chrome', type=Path, default=Path(os.environ.get('ProgramFiles', 'C:/Program Files')) /
                        'Google/Chrome/Application/chrome.exe')


def add_case_arguments(parser):
    add_tool_arguments(parser)
    parser.add_argument('--output-dir', type=Path, help=argparse.SUPPRESS)


def review_output(prefix, directory=None):
    if directory is not None:
        directory.mkdir()
        return directory
    base = ROOT / 'artifacts/reviews'
    base.mkdir(parents=True, exist_ok=True)
    return Path(mkdtemp(prefix=f'{prefix}-', dir=base))


def review_cli(case, argv=None):
    parser = argparse.ArgumentParser(description=case.title)
    add_case_arguments(parser)
    args = parser.parse_args(argv)
    output = review_output(case.output_prefix, args.output_dir)
    fixture_path = case.files / 'fixture.json'
    shutil.copyfile(fixture_path, output / fixture_path.name)
    fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
    report = run_review(case, output, fixture, args.npm_cache.resolve(), args.playwright_path.resolve(), args.chrome.resolve())
    write_report(case, output, report)
    print(f"Review: {report['result']} · {output / 'report.md'}")
    return 0 if report['result'] == 'passed' else 1
