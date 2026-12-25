"""Offline release rehearsal: T02/T12/T15 by default, public checks or full with archived T14."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from threading import Thread
from zipfile import ZipFile

from apps.api.server import create_server
from generator import document_files, document_spec
from runner.browser import _port, _wait_for_http
from runner.build import docker_preflight
from runner.release_checks import (Blocked, DockerBlocked, check_contract, check_layout, check_repair, check_sample,
                                   group_results, require_build, review_history, write_json)
from runner.ticket_migration_drill import _run, run_acceptance


ROOT = Path(__file__).resolve().parents[1]
NPM = 'npm.cmd' if os.name == 'nt' else 'npm'


def check_api(output):
    loader = unittest.TestLoader()
    loader.testNamePatterns = ['*.test_contract_*']
    suite = loader.discover(str(ROOT / 'tests'), pattern='test_http_api.py')
    log = output / 'http-tests.txt'
    with log.open('w', encoding='utf-8') as stream:
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped:
        raise AssertionError('T02 failed or skipped tests; see http-tests.txt')
    evidence = log.read_text(encoding='utf-8')
    for name in ('test_contract_import_reports_unresolved_mapping_and_accepts_manual_retry',
                 'test_contract_without_status_description_preserves_explicit_labels_in_b',
                 'test_contract_without_status_enum_accepts_explicit_options_on_retry',
                 'test_contract_import_rejects_external_reference_without_outbound_connection'):
        if name not in evidence:
            raise AssertionError(f'Missing T02 evidence: {name}')
    return {'tests': result.testsRun, 'evidence': log.name}


def require_browser_tools(cache, playwright, chrome):
    if not cache.is_dir():
        raise Blocked('Offline npm cache is missing')
    if not shutil.which(NPM) or not shutil.which('node'):
        raise Blocked('Node or npm is missing')
    if not (playwright / 'package.json').is_file() or not chrome.is_file():
        raise Blocked('Playwright or Chrome is missing')


def build_project(project, cache, *, env=None):
    npm = shutil.which(NPM)
    _run([npm, 'ci', '--offline', '--ignore-scripts', '--no-audit', '--no-fund', '--cache', str(cache)], cwd=project, env=env)
    _run([npm, 'run', 'build'], cwd=project, env=env)
    if not (project / 'dist/index.html').is_file():
        raise AssertionError('Missing production build output')


def browser_check(origin, output, playwright, chrome, run_id=''):
    result = _run(['node', str(ROOT / 'runner/export_check.cjs'), origin, str(output), run_id],
                  cwd=ROOT, timeout=90, env={**os.environ, 'PW_LOCAL': str(playwright), 'FRONTCRAFT_CHROME': str(chrome)})
    return json.loads(result.stdout)


def download_export(server, output, playwright, chrome):
    runtime = server.runtime
    project = runtime.create_project('文档管理')
    examples = ROOT / 'examples/documents'
    contract = runtime.import_contract(project['id'],
                                       json.loads((examples / 'documents.openapi.json').read_text(encoding='utf-8')),
                                       json.loads((examples / 'page-mapping.json').read_text(encoding='utf-8')))
    run = runtime.start_run(project['id'], contract['id'], '生成文档管理页面，优先使用 B 分栏', 't12', mode='fixed')
    selected = runtime.submit_decision(run['id'], 'layout-choice', 1, 'B')
    build = runtime.check_build(selected['activeRevision']['id'])
    write_json(output / 'docker-build.json', build)
    require_build(build)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        return browser_check(f'http://127.0.0.1:{server.server_port}', output, playwright, chrome, run['id'])
    finally:
        server.shutdown()
        thread.join()


def unpack_export(archive, destination):
    # Do not run arbitrary downloaded npm scripts on the host, even in offline mode.
    # SQLite snapshots sort PageSpec keys before the generated Vue and Vite files embed them.
    expected = document_files(json.loads(json.dumps(document_spec('split'), sort_keys=True)))
    with ZipFile(archive) as bundle:
        if sorted(bundle.namelist()) != sorted(expected) or any(
                bundle.read(name) != content.encode('utf-8') for name, content in expected.items()):
            raise AssertionError('Downloaded ZIP differs from the trusted fixed B template')
        bundle.extractall(destination)


def build_workbench(root, cache, *, env=None):
    workbench = root / 'apps/workbench'
    source = ROOT / 'apps/workbench'
    shutil.copytree(source / 'src', workbench / 'src')
    for filename in ('package.json', 'package-lock.json', 'index.html', 'tsconfig.json', 'vite.config.ts'):
        shutil.copyfile(source / filename, workbench / filename)
    # ExternalContract.vue resolves these repository fixtures relative to apps/workbench/src.
    fixtures = ('examples/inspections/inspections.openapi.json', 'examples/inspections/page-mapping.json',
                'examples/inspections/inspections.json', 'examples/tickets/tickets.json',
                'examples/tickets/tickets.openapi.json', 'examples/tickets/page-mapping.json')
    for filename in fixtures:
        target = root / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / filename, target)
    build_project(workbench, cache, env=env)
    return workbench


def check_workbench(output, cache, playwright, chrome):
    with TemporaryDirectory(prefix='frontcraft-fixed-') as temporary:
        workbench = build_workbench(Path(temporary), cache)
        write_json(output / 'workbench-build.json', {'result': 'passed', 'entrySha256': hashlib.sha256(
            (workbench / 'dist/index.html').read_bytes()).hexdigest()})
        env = {**os.environ, 'PW_LOCAL': str(playwright), 'PYTHON_EXE': sys.executable,
               'FRONTCRAFT_CHROME': str(chrome), 'FRONTCRAFT_TEST_WORKBENCH': str(workbench),
               'FRONTCRAFT_TEST_ROOT': temporary, 'FRONTCRAFT_TEST_API_PORT': str(_port()),
               'FRONTCRAFT_TEST_WEB_PORT': str(_port()), 'FRONTCRAFT_CHECKPOINTS': str(output / 'checkpoints.json'),
               'PREVIEW_SCREENSHOT': str(output / 'edit.png')}
        result = _run(['node', 'tests/workbench_browser.cjs'], cwd=ROOT, env=env)
        (output / 'workbench.log').write_bytes(result.stdout)
        return {'workbenchBuild': 'passed'}


def check_export(output, cache, playwright, chrome):
    with TemporaryDirectory(prefix='frontcraft-t12-') as temporary:
        root = Path(temporary)
        workbench = build_workbench(root, cache)
        with create_server(root / 'runtime.sqlite3', web_root=workbench / 'dist', build_cache=cache) as server:
            download = download_export(server, output, playwright, chrome)

        archive = output / 'frontcraft-documents-b-split.zip'
        project = root / 'standalone'
        unpack_export(archive, project)
        build_project(project, cache)
        port = _port()
        origin = f'http://127.0.0.1:{port}'
        with subprocess.Popen(['node', 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', str(port),
                               '--strictPort'], cwd=project, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as vite:
            try:
                _wait_for_http(origin, vite)
                preview = browser_check(origin, output, playwright, chrome)
            finally:
                if vite.poll() is None:
                    vite.terminate()
        return {'workbenchBuild': 'passed', 'docker': 'docker-build.json', 'download': download,
                'zipSha256': hashlib.sha256(archive.read_bytes()).hexdigest(), 'standaloneBuild': 'passed',
                'preview': preview}


def attempt(folder, check, tools=None, *args):
    folder.mkdir(parents=True, exist_ok=True)
    print(f'{folder.name} starting', flush=True)
    try:
        if tools:
            require_browser_tools(*tools)
            evidence = check(folder, *tools, *args)
        else:
            evidence = check(folder)
        return {'result': 'passed', **evidence}
    except (Blocked, TimeoutError, subprocess.TimeoutExpired) as error:
        return {'result': 'blocked', 'reason': str(error)}
    except Exception as error:
        # Existing helpers report npm and Chrome exit diagnostics via RuntimeError.
        reason = str(error)
        markers = ('ENOTCACHED', 'Vite preview did not become ready', '"result":"blocked"',
                   'browserType.launch:', 'service did not start:', 'workbench acceptance timeout')
        blocked = any(marker in reason for marker in markers)
        return {'result': 'blocked' if blocked else 'failed', 'reason': f'{type(error).__name__}: {reason}'}


def read_group(folder, ids, run):
    path = folder / 'checkpoints.json'
    try:
        completed = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
        if not isinstance(completed, dict) or any(
                key not in ids or not isinstance(item, dict) or 'result' in item for key, item in completed.items()):
            raise ValueError('Expected per-case objects')
    except (OSError, ValueError) as error:
        return {key: {'result': 'blocked', 'reason': f'Invalid checkpoints.json: {error}'} for key in ids}
    if 'T08' in ids and run['result'] == 'passed':
        # Only BrowserCheck has verified the viewport array and its screenshot files.
        completed['T08'] = {'widths': run['widths']}
    return group_results(ids, run, completed)


def combined(parts):
    for result in ('failed', 'blocked', 'not_run'):
        for name, part in parts.items():
            if part['result'] == result:
                return {'result': result, 'reason': f"{name}: {part.get('reason', result)}", 'parts': parts}
    return {'result': 'passed', 'parts': parts}


def run_cases(output, cache, playwright, chrome, full=False, *, public=False):
    tools = cache, playwright, chrome
    extended = full or public
    ids = ('T02', 'T12', 'T15')
    if extended:
        ids = [f'T{i:02}' for i in range(1, 16) if i != 14 or full]
    cases = {key: {'result': 'not_run'} for key in ids}
    write_json(output / 'results.json', cases)

    def record(key, report):
        cases[key] = report
        write_json(output / 'results.json', cases)
        print(f"{key} {report['result']}", flush=True)

    docker_report = None
    docker_path = output / 'docker-preflight.json'

    def docker_case(folder, check, *args):
        def checked(directory, *tools):
            nonlocal docker_report
            if docker_report is None:
                docker_report = docker_preflight()
                write_json(docker_path, docker_report)
                print(f"Docker preflight {docker_report['result']} ({docker_path.name})", flush=True)
            block = docker_report.get('runtimeBlock', docker_report)
            if block['result'] == 'blocked':
                return {'result': 'blocked', 'reason': block['summary'], 'evidence': docker_path.name}
            try:
                return check(directory, *tools, *args)
            except DockerBlocked as error:
                docker_report['runtimeBlock'] = {'result': 'blocked', 'source': directory.relative_to(output).as_posix(),
                                                 'summary': str(error)}
                write_json(docker_path, docker_report)
                raise

        return attempt(output / folder, checked, tools)

    if extended:
        record('T01', attempt(output / 'T01', check_contract))
    record('T02', attempt(output / 'T02', check_api))
    if extended:
        workbench = attempt(output / 'workbench', check_workbench, tools)
        fixed = read_group(output / 'workbench', ('T03', 'T10', 'T07', 'T13'), workbench)
        for key in ('T10', 'T07', 'T13'):
            record(key, {**fixed[key], 'evidence': 'workbench'})

        a = docker_case('A', check_layout, 'table-drawer')
        b = docker_case('B', check_layout, 'split')
        pages = read_group(output / 'B', ('T06', 'T05', 'T04', 'T08'), b)
        for key, report in pages.items():
            record(key, {'evidence': 'B', **report})
        comparison = combined({'workbench': fixed['T03'], 'A': a, 'B': b})
        if comparison['result'] == 'passed' and a['recordsSha256'] != b['recordsSha256']:
            comparison.update(result='failed', reason='Different A/B input records')
        record('T03', comparison)
        fixtures = ('long-name-overflow', 'unrepairable-overflow')
        record('T09', combined({name: docker_case(f'T09/{name}', check_repair, name) for name in fixtures}))
        record('T11', docker_case('T11', check_sample))
    record('T12', docker_case('T12', check_export))
    if full:
        record('T14', {'mode': 'historical_review', 'modelCalls': 0, **attempt(output / 'T14', review_history)})
    record('T15', attempt(output / 'T15', run_acceptance, tools))
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('--npm-cache', '--playwright-path', '--chrome'):
        parser.add_argument(flag, type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--public', action='store_true', help='T01–T13 and T15; exclude private T14 history')
    modes.add_argument('--full', action='store_true', help='T01–T15; T14 is historical review only')
    args = parser.parse_args()
    now = datetime.now().astimezone()
    base = ROOT / 'artifacts/release-preflight'
    base.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(dir=base, prefix=now.strftime('%Y%m%d-%H%M%S-')))
    print(f'Evidence: {output}', flush=True)
    command = './Test-OfflineRelease.ps1'
    if args.public:
        command += ' -Public'
        print('Public: T14 excluded (private historical review)', flush=True)
    elif args.full:
        command += ' -Full'
    status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT.parent, encoding='utf-8')
    write_json(output / 'environment.json', {
        'started': now.isoformat(), 'python': platform.python_version(), 'platform': platform.platform(),
        'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT.parent, text=True).strip(),
        'dirty': bool(status), 'changes': status.splitlines(), 'command': command,
        **({'excludedCases': ['T14']} if args.public else {}),
        'modelCalls': 0, 'npmCache': str(args.npm_cache), 'playwright': str(args.playwright_path),
        'chrome': str(args.chrome),
    })
    cases = run_cases(output, args.npm_cache, args.playwright_path, args.chrome, full=args.full, public=args.public)
    return 0 if all(case['result'] == 'passed' for case in cases.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
