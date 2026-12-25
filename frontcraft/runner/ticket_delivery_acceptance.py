"""Reproduce the workbench ticket delivery in an isolated local rehearsal."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from threading import Thread
from zipfile import ZipFile

from apps.api.server import create_server
from generator.migration_drill import project_files
from runner.build import docker_preflight
from runner.release_checks import Blocked, require, require_pass, write_json
from runner.release_preflight import ROOT, build_project, build_workbench, require_browser_tools
from runner.ticket_migration_drill import CHECK, _port, _wait


ARCHIVE = 'frontcraft-tickets-b-split.zip'
WORKBENCH_CHECK = ROOT / 'tests/ticket_delivery_browser.cjs'
TOOL_ENV = ('PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'TEMP', 'TMP', 'HOME', 'USERPROFILE',
            'LOCALAPPDATA', 'APPDATA', 'ProgramFiles', 'SystemDrive', 'XDG_RUNTIME_DIR')


def unpack_ticket(archive, destination):
    # Never install or execute from a ZIP unless every member equals the repository template.
    files = project_files()
    with ZipFile(archive) as bundle:
        require(sorted(bundle.namelist()) == sorted(files), 'Downloaded ZIP member list differs from the fixed ticket template')
        require(all(bundle.read(name) == content.encode('utf-8') for name, content in files.items()),
                'Downloaded ZIP bytes differ from the fixed ticket template')
        bundle.extractall(destination)
    return {'files': sorted(files), 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}


def _browser(script, evidence, env, *args):
    result = subprocess.run(['node', str(script), *args], cwd=ROOT, env=env, capture_output=True, timeout=195)
    evidence.with_suffix('.log').write_bytes(result.stdout + result.stderr)
    if result.returncode == 2:
        raise Blocked(f'{script.name} blocked; see {evidence.with_suffix(".log").name}')
    require(result.returncode == 0, f'{script.name} failed; see {evidence.with_suffix(".log").name}')
    report = json.loads(result.stdout)
    require(report.get('result') == 'passed', f'{script.name} did not record a pass')
    write_json(evidence, report)
    return report


def _workbench_phase(db, web_root, output, cache, env, port, phase, state):
    with create_server(db, port=port, web_root=web_root, build_cache=cache) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            origin = f'http://127.0.0.1:{server.server_port}'
            return (server.server_port, _browser(WORKBENCH_CHECK, output / f'workbench-{phase}.json', env,
                                                 origin, str(output), phase, str(state)))
        finally:
            server.shutdown()
            worker.join()


def run_workbench(root, web_root, output, cache, env):
    db = root / 'runtime.sqlite3'
    state = root / 'browser-state.json'
    port, prepared = _workbench_phase(db, web_root, output, cache, env, 0, 'prepare', state)
    # The first listener and its SQLite connection are closed before reopening either.
    _, resumed = _workbench_phase(db, web_root, output, cache, env, port, 'resume', state)
    report = {**prepared, **resumed}
    write_json(output / 'workbench.json', report)
    return report


def check_standalone(project, output, env):
    port = _port()
    origin = f'http://127.0.0.1:{port}'
    env = {**env, 'FRONTCRAFT_TICKET_ORIGIN': origin, 'FRONTCRAFT_TICKET_EVIDENCE': str(output)}
    with subprocess.Popen(['node', 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', str(port),
                           '--strictPort'], cwd=project, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as vite:
        try:
            _wait(origin, vite)
            return _browser(CHECK, output / 'standalone-browser.json', env)
        finally:
            if vite.poll() is None:
                vite.terminate()
            try:
                vite.wait(timeout=5)
            except subprocess.TimeoutExpired:
                vite.kill()
                vite.wait(timeout=5)


def run_acceptance(output, cache, playwright, chrome):
    report = {'stage': 'tools', 'modelCalls': 0}
    env = {name: os.environ[name] for name in TOOL_ENV if name in os.environ}
    env.update({'PW_LOCAL': str(playwright), 'FRONTCRAFT_CHROME': str(chrome),
                'npm_config_offline': 'true', 'npm_config_update_notifier': 'false'})
    try:
        require_browser_tools(cache, playwright, chrome)
        report['stage'] = 'docker-preflight'
        probe = docker_preflight()
        write_json(output / 'docker-preflight.json', probe)
        require_pass(probe)
        with TemporaryDirectory(prefix='frontcraft-ticket-delivery-') as temporary:
            root = Path(temporary)
            report['stage'] = 'workbench-build'
            workbench = build_workbench(root, cache, env=env)
            report['stage'] = 'workbench-download'
            report['workbench'] = run_workbench(root, workbench / 'dist', output, cache, env)
            # The Workbench API and its data store are closed before the independent run.
            report['stage'] = 'verify-download'
            project = root / 'standalone'
            report['archive'] = unpack_ticket(output / ARCHIVE, project)
            report['stage'] = 'standalone-build'
            build_project(project, cache, env=env)  # The locked build runs typecheck before Vite.
            report['standaloneBuild'] = {'install': 'offline', 'typecheck': 'passed', 'build': 'passed'}
            report['stage'] = 'standalone-browser'
            report['standaloneBrowser'] = check_standalone(project, output, env)
    except (Blocked, TimeoutError, subprocess.TimeoutExpired) as error:
        report.update(result='blocked', reason=str(error))
    except Exception as error:
        reason = str(error)
        blocked = ('ENOTCACHED', 'Vite preview did not become ready')
        report.update(result='blocked' if any(marker in reason for marker in blocked) else 'failed',
                      reason=f'{type(error).__name__}: {reason}')
    else:
        report.update(result='passed', stage='done')
    write_json(output / 'report.json', report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description='离线复验工作台合成工单 B 的构建、下载和独立运行')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/ticket-delivery')
    parser.add_argument('--npm-cache', type=Path, default=Path.home() / '.npm-cache')
    parser.add_argument('--playwright-path', type=Path,
                        default=Path.home() / '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')
    parser.add_argument('--chrome', type=Path, default=Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe'))
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(dir=args.output.resolve(), prefix='run-'))
    print(f'Evidence: {output}', flush=True)
    report = run_acceptance(output, args.npm_cache.resolve(), args.playwright_path.resolve(), args.chrome.resolve())
    print(json.dumps(report, ensure_ascii=False))
    return {'passed': 0, 'failed': 1, 'blocked': 2}[report['result']]


if __name__ == '__main__':
    raise SystemExit(main())
