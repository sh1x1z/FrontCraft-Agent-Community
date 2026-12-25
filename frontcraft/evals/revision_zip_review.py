"""Rehearse selected revision delivery from two trusted synthetic ZIPs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, gettempdir
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from evals import review_runtime as runtime
from runner.browser import _port, _wait_for_http


FILES = Path(__file__).with_suffix('')
TITLE = '模拟第 06 题 · 选中版本 ZIP 独立交付离线评审'
CONTROL = 'wrong-version'
EXPECTED_FAILURES = ('selected-title',)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def project_versions(fixture):
    candidate = FILES / 'candidate'
    names = ('README.md', 'index.html', 'vite.config.ts', 'src/main.ts', 'src/App.vue')
    shared = {name: (candidate / name).read_bytes() for name in names}
    locked = runtime.ROOT / 'apps/workbench'
    package = json.loads((locked / 'package.json').read_bytes())
    lock = json.loads((locked / 'package-lock.json').read_bytes())
    name = 'frontcraft-calibration-review'
    package.update(name=name, scripts={'typecheck': package['scripts']['typecheck'], 'build': 'vite build'})
    lock['name'] = lock['packages']['']['name'] = name
    shared.update({'package.json': json_bytes(package), 'package-lock.json': json_bytes(lock),
                   'tsconfig.json': (locked / 'tsconfig.json').read_bytes()})
    return {key: {**shared, 'src/revision.json': json_bytes({'id': key, **version})}
            for key, version in fixture['versions'].items()}


def pack_revision(destination, versions, version):
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED) as bundle:
        for name, content in sorted(versions[version].items()):
            bundle.writestr(name, content)


def unpack_revision(archive, destination, versions):
    if any(destination.iterdir()):
        raise ValueError('Review destination must be empty.')
    with ZipFile(archive) as bundle:
        entries = bundle.infolist()
        for candidate in versions.values():
            if (sorted(entry.filename for entry in entries) == sorted(candidate)
                    and all(entry.file_size == len(candidate[entry.filename]) for entry in entries)
                    and all(bundle.read(entry) == candidate[entry.filename] for entry in entries)):
                # Write only the reviewed bytes to trusted paths, not archive-supplied metadata.
                for name, content in candidate.items():
                    target = destination / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                return sorted(candidate)
    raise ValueError('ZIP does not match either complete trusted synthetic project.')


def judge(observation, fixture):
    failed = []
    if observation['pageErrors']:
        failed.append('page-error')
    if observation['externalRequests']:
        failed.append('external-request')
    if stopped := observation['stoppedAt']:
        failed.append(f'interaction:{stopped}')
    expected = fixture['expected']
    if observation['title'] != expected['title'] or observation['draftVisible'] != expected['draftVisible']:
        failed.append('selected-title')
    failed.extend(f'detail:{field}' for field in ('detailHeading', 'result', 'reference')
                  if observation[field] != expected[field])
    return failed


def build_project(project, output, cache, npm, environment, candidate):
    commands = (
        ('install', ['ci', '--offline', '--ignore-scripts', '--no-audit', '--no-fund']),
        ('typecheck', ['run', 'typecheck']),
        ('build', ['run', 'build']),
    )
    for stage, command in commands:
        exit_code = runtime.run_logged([npm, *command], project, {**environment, 'npm_config_cache': str(cache)},
                                       output, stage, 180)
        candidate['exitCodes'][stage] = exit_code
        if exit_code:
            if stage == 'install' and b'ENOTCACHED' in (output / 'install.stderr.txt').read_bytes():
                candidate.update(build='blocked', result='blocked', reason='Offline npm cache is missing a dependency.')
            else:
                candidate.update(build='failed', result='failed', reason=f'{stage} exited with {exit_code}.')
            return
    if not (project / 'dist/index.html').is_file():
        candidate.update(build='failed', result='failed', reason='Build did not emit dist/index.html.')
    else:
        candidate['build'] = 'passed'


def observe(project, output, node, environment):
    port = _port()
    origin = f'http://127.0.0.1:{port}/'
    preview = [node, './node_modules/vite/bin/vite.js', 'preview', '--host', '127.0.0.1', '--port', str(port),
               '--strictPort']
    with (output / 'preview.stdout.txt').open('wb') as stdout, (output / 'preview.stderr.txt').open('wb') as stderr:
        with subprocess.Popen(preview, cwd=project, env=environment, stdout=stdout, stderr=stderr) as server:
            try:
                _wait_for_http(origin, server)
                exit_code = runtime.run_logged([node, str(FILES / 'check.cjs'), origin, str(output)],
                                               project, environment, output, 'browser', 45)
            finally:
                server.terminate()
    if exit_code:
        raise RuntimeError('Chrome did not collect evidence; see browser.stderr.txt.')
    return json.loads((output / 'browser.stdout.txt').read_bytes())


def run_review(output, fixture, cache, temp_root, npm, node, environment):
    candidates = {name: {'build': 'not_run', 'result': 'not_run', 'exitCodes': {}, 'failedChecks': []}
                  for name in ('reference', CONTROL)}
    report = {'source': 'synthetic-review-drill', 'caseId': 'revision-zip', 'modelCalls': 0,
              'result': 'failed', 'candidates': candidates}
    if temp_root.resolve().is_relative_to(runtime.ROOT.parent):
        return {**report, 'result': 'blocked', 'reason': 'Temporary review directory must be outside the checkout.'}
    versions = project_versions(fixture)
    revision_ids = {'reference': fixture['selected'], CONTROL: fixture['previous']}
    with TemporaryDirectory(prefix='frontcraft-zip-review-', dir=temp_root) as temporary:
        for name, candidate in candidates.items():
            evidence = output / name
            evidence.mkdir()
            project = Path(temporary) / name
            project.mkdir()
            archive = evidence / 'delivery.zip'
            try:
                pack_revision(archive, versions, revision_ids[name])
                entries = unpack_revision(archive, project, versions)
                candidate.update(revision=revision_ids[name], zipEntries=entries,
                                 zipSha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                                 lockSha256=hashlib.sha256((project / 'package-lock.json').read_bytes()).hexdigest())
                for filename in ('README.md', 'package-lock.json'):
                    shutil.copyfile(project / filename, evidence / filename)
                build_project(project, evidence, cache, npm, environment, candidate)
            except (ValueError, BadZipFile) as exc:
                candidate.update(build='failed', result='failed', reason=str(exc))
            except (OSError, subprocess.TimeoutExpired) as exc:
                candidate.update(build='blocked', result='blocked', reason=str(exc))
        if any(candidate['build'] != 'passed' for candidate in candidates.values()):
            report['reason'] = 'Preview and browser skipped: not all archives built successfully.'
            if any(candidate['build'] == 'blocked' for candidate in candidates.values()):
                report['result'] = 'blocked'
            return report
        for name, candidate in candidates.items():
            evidence = output / name
            try:
                observation = observe(Path(temporary) / name, evidence, node, environment)
            except TimeoutError:
                candidate.update(result='failed', failedChecks=['preview-start'], reason='Local preview did not start.')
                continue
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                candidate.update(result='blocked', reason=str(exc))
                continue
            runtime.write_json(evidence / 'observation.json', observation)
            failed = judge(observation, fixture)
            candidate.update(result='failed' if failed else 'passed', failedChecks=failed,
                             browserVersion=observation['browserVersion'])
    report['result'] = runtime.paired_result(candidates['reference'], candidates[CONTROL], EXPECTED_FAILURES)
    return report


def write_report(output, report):
    runtime.write_json(output / 'report.json', report)
    lines = [f'# {TITLE}', '', f"对照演练：**{report['result']}** · 模型调用：0", '',
             '固定合成版本，不计入真实保留集或模型 A/B/C。', '',
             '[评审夹具](fixture.json) · [结构化报告](report.json)', '']
    if reason := report.get('reason'):
        lines.extend([reason, ''])
    for name, candidate in report['candidates'].items():
        failed = ', '.join(candidate['failedChecks']) or '—'
        lines.extend([f'## {name}', '', f"构建：{candidate['build']}；判定：{candidate['result']}；失败检查：{failed}", ''])
        if reason := candidate.get('reason'):
            lines.extend([reason, ''])
        if candidate['exitCodes']:
            codes = ', '.join(f'{stage}={code}' for stage, code in candidate['exitCodes'].items())
            lines.extend([f'实际退出码：{codes}', ''])
        links = [f'[{path.name}]({name}/{path.name})' for path in sorted((output / name).glob('*'))]
        lines.extend([' · '.join(links) or '未执行。', ''])
    (output / 'report.md').write_text('\n'.join(lines), encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=TITLE)
    runtime.add_case_arguments(parser)
    args = parser.parse_args(argv)
    output = runtime.review_output('revision-zip', args.output_dir)
    fixture_path = FILES / 'fixture.json'
    shutil.copyfile(fixture_path, output / fixture_path.name)
    fixture = json.loads(fixture_path.read_bytes())
    node = shutil.which('node')
    npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
    cache, playwright, chrome = args.npm_cache.resolve(), args.playwright_path.resolve(), args.chrome.resolve()
    environment = {name: value for name in runtime.TOOL_ENV if (value := os.environ.get(name))}
    environment.update(PW_LOCAL=str(playwright), FRONTCRAFT_CHROME=str(chrome), npm_config_offline='true',
                       npm_config_update_notifier='false')
    if not (node and npm and cache.is_dir() and (playwright / 'package.json').is_file() and chrome.is_file()):
        report = {'source': 'synthetic-review-drill', 'caseId': 'revision-zip', 'modelCalls': 0, 'result': 'blocked',
                  'reason': 'Need Node/npm, local npm cache, Playwright and Chrome.', 'candidates': {}}
    else:
        report = run_review(output, fixture, cache, Path(gettempdir()), npm, node, environment)
    write_report(output, report)
    print(f"Review: {report['result']} · {output / 'report.md'}")
    return 0 if report['result'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
