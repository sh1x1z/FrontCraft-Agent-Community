import hashlib
import json
import subprocess
import unittest
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from generator import document_spec
from runner.browser import BrowserCheck


def script_report():
    return json.dumps({
        'result': 'passed', 'step': 'done', 'browserVersion': '159.0.8154.107',
        'viewports': [{'width': width, 'overflow': 0, 'drawer': width < 1024}
                      for width in (1440, 1280, 1024, 1023, 768, 390)],
    }).encode()


class FakeVite:
    def __init__(self, *args, **kwargs):
        self.returncode = None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def wait(self, timeout=None):
        return self.returncode


class BrowserRunnerTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.cache = root / 'npm-cache'
        self.cache.mkdir()
        self.evidence = root / 'evidence'
        self.playwright = root / 'playwright'
        self.playwright.mkdir()
        self.playwright.joinpath('package.json').write_text('{}', encoding='utf-8')
        self.spec = document_spec('split')
        self.enterContext(patch('runner.browser.shutil.which', side_effect=lambda program: program))

    def runner(self, **kwargs):
        return BrowserCheck(self.cache, self.evidence, self.playwright, **kwargs)

    def test_missing_environment_is_blocked_without_starting_processes(self):
        execute, launch = Mock(), Mock()
        report = BrowserCheck(self.cache / 'missing', self.evidence, self.playwright, run=execute, launch=launch)(self.spec)
        self.assertEqual((report['result'], report['stage']), ('blocked', 'install'))
        execute.assert_not_called()
        launch.assert_not_called()

    def test_legacy_spec_with_no_page_passes_template_validation(self):
        execute = Mock()
        legacy_spec = {key: value for key, value in self.spec.items() if key != 'page'}

        report = BrowserCheck(
            self.cache / 'missing', self.evidence, self.playwright, run=execute,
        )(legacy_spec)

        self.assertEqual(report['stage'], 'install')
        execute.assert_not_called()

    def test_template_is_validated_before_processes(self):
        execute = Mock()
        invalid = {**self.spec, 'api': {**self.spec['api'], 'listPath': 'https://example.invalid'}}
        report = self.runner(run=execute)(invalid)
        self.assertEqual(report['stage'], 'template')
        execute.assert_not_called()

    def test_runs_only_generated_project_and_hashes_evidence(self):
        execute = Mock(side_effect=[subprocess.CompletedProcess([], 0, b''),
                                    subprocess.CompletedProcess([], 0, script_report())])
        vite = FakeVite()

        def run_script(args, **kwargs):
            if args[-1].endswith('browser_check.cjs'):
                folder = Path(kwargs['env']['FRONTCRAFT_BROWSER_EVIDENCE'])
                for width in (1440, 1280, 1024, 1023, 768, 390):
                    (folder / f'{width}.png').write_bytes(b'screenshot')
            return execute(args, **kwargs)

        launch = Mock(return_value=vite)
        with patch('runner.browser._wait_for_http'), patch.dict('os.environ', {
            'DEEPSEEK_API_KEY': 'private', 'NODE_OPTIONS': '--require=private',
        }):
            report = self.runner(run=run_script, launch=launch)(self.spec)
        self.assertEqual(report['result'], 'passed')
        self.assertEqual(report['viewports'][-1], {'width': 390, 'overflow': 0, 'drawer': True})
        self.assertEqual(execute.call_args_list[0].args[0][1:5], ['ci', '--offline', '--ignore-scripts', '--no-audit'])
        self.assertIn('127.0.0.1', launch.call_args.args[0])
        for call in [*execute.call_args_list, launch.call_args]:
            self.assertNotIn('NODE_OPTIONS', call.kwargs['env'])
            self.assertNotIn('DEEPSEEK_API_KEY', call.kwargs['env'])
            self.assertFalse(call.kwargs['cwd'].exists())
        self.assertEqual((self.evidence / report['evidence'][0]['path']).read_bytes(), b'screenshot')
        self.assertEqual(report['evidence'][0]['sha256'], hashlib.sha256(b'screenshot').hexdigest())
        self.assertTrue(vite.terminated)

    def test_report_without_evidence_is_blocked(self):
        run = Mock(side_effect=[subprocess.CompletedProcess([], 0, b''),
                                subprocess.CompletedProcess([], 0, script_report())])
        with patch('runner.browser._wait_for_http'):
            report = self.runner(run=run, launch=lambda *args, **kwargs: FakeVite())(self.spec)
        self.assertEqual((report['result'], report['stage']), ('blocked', 'evidence'))

    def test_offline_case_requires_build_and_explicit_evidence_for_short_flow(self):
        execute = Mock()
        runner = self.runner(run=execute, launch=FakeVite, checkpoints=self.evidence / 'checkpoints.json')
        report = runner(self.spec, evaluation='empty-list')
        self.assertEqual(report['result'], 'blocked')
        execute.assert_not_called()
        payload = json.loads(script_report())
        payload['viewports'] = []
        execute.side_effect = [subprocess.CompletedProcess([], 0, b''),
                               subprocess.CompletedProcess([], 0, json.dumps(payload).encode())]
        with patch('runner.browser._wait_for_http'):
            report = runner(self.spec, evaluation='empty-list', build_project_hash=report['projectHash'])
        self.assertEqual(report['result'], 'blocked')
        self.assertEqual(execute.call_args.kwargs['env']['FRONTCRAFT_EVALUATION'], 'empty-list')

    def test_timeout_reaps_vite(self):
        vite = FakeVite()
        run = Mock(side_effect=[subprocess.CompletedProcess([], 0, b''), subprocess.TimeoutExpired(['node'], 10)])
        with patch('runner.browser._wait_for_http'):
            report = self.runner(run=run, launch=lambda *args, **kwargs: vite)(self.spec)
        self.assertEqual((report['result'], report['stage']), ('blocked', 'timeout'))
        self.assertTrue(vite.terminated)

    def test_missing_chrome_is_blocked_without_raw_error(self):
        run = Mock(side_effect=[subprocess.CompletedProcess([], 0, b''), subprocess.CompletedProcess(
            [], 1, b'{"result":"blocked","step":"chrome","summary":"private"}')])
        with patch('runner.browser._wait_for_http'):
            report = self.runner(run=run, launch=FakeVite)(self.spec)
        self.assertEqual((report['result'], report['stage']), ('blocked', 'chrome'))
        self.assertNotIn('private', str(report))

    def test_repair_fixture_is_passed_only_to_browser_harness(self):
        calls = []
        execute = Mock(side_effect=[subprocess.CompletedProcess([], 0, b''),
                                    subprocess.CompletedProcess([], 1, json.dumps({
                                        'result': 'failed', 'step': 'viewport_390', 'browserVersion': '159.0.8154.107',
                                        'viewports': [{'width': width, 'overflow': 0, 'drawer': width < 1024} for width in (1440, 1280, 1024, 1023, 768)] +
                                                    [{'width': 390, 'overflow': 24, 'drawer': True}],
                                    }).encode())])
        def run_script(args, **kwargs):
            calls.append(kwargs['env'])
            if args[-1].endswith('browser_check.cjs'):
                folder = Path(kwargs['env']['FRONTCRAFT_BROWSER_EVIDENCE'])
                (folder / '390.png').write_bytes(b'failed screenshot')
            return execute(args, **kwargs)
        with patch('runner.browser._wait_for_http'):
            report = self.runner(run=run_script, launch=lambda *args, **kwargs: FakeVite())(
                self.spec, fixture='long-name-overflow', attempt=0)
        self.assertEqual(report['result'], 'failed')
        self.assertEqual(report['viewports'][-1]['overflow'], 24)
        self.assertEqual(len(report['evidence']), 1)
        self.assertEqual(calls[-1].get('FRONTCRAFT_REPAIR_FIXTURE'), 'long-name-overflow')
        self.assertNotIn('FRONTCRAFT_REPAIR_FIXTURE', calls[0])

    def test_local_sample_api_mode_uses_real_loopback_requests_and_reports_them(self):
        calls = []
        proxy_config_text = []
        def run(args, **kwargs):
            calls.append((args, kwargs))
            if args[0].endswith(('npm', 'npm.cmd')):
                return subprocess.CompletedProcess(args, 0, b'')
            config = Path(kwargs['cwd']) / 'vite.sample-api.config.ts'
            config_text = config.read_text(encoding='utf-8')
            proxy_config_text.append(config_text)
            import re
            target = re.search(r"target: ['\"](http://127\.0\.0\.1:\d+)['\"]", config_text).group(1)
            requests = [
                '/api/documents?page=1&size=10',
                '/api/documents?name=%E6%8E%A5%E5%85%A5&status=FAILED&page=1&size=10',
                '/api/documents?page=2&size=10',
                '/api/documents/doc-017',
            ]
            for path in requests:
                with urllib.request.urlopen(target + path, timeout=3) as response:
                    response.read()
            folder = Path(kwargs['env']['FRONTCRAFT_BROWSER_EVIDENCE'])
            for width in (1440, 1280, 1024, 1023, 768, 390):
                (folder / f'{width}.png').write_bytes(b'local-api-screenshot')
            report = {
                'result': 'passed', 'step': 'done', 'browserVersion': '159.0.8154.107',
                'viewports': [{'width': width, 'overflow': 0, 'drawer': width < 1024}
                              for width in (1440, 1280, 1024, 1023, 768, 390)],
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(report).encode())

        launch = Mock(return_value=FakeVite())
        with patch('runner.browser._wait_for_http'):
            report = self.runner(run=run, launch=launch)(
                self.spec, build_project_hash=hashlib.sha256(json.dumps(
                    __import__('generator').document_files(self.spec), sort_keys=True, ensure_ascii=False
                ).encode()).hexdigest(), api_mode='local-sample')
        self.assertEqual(report['result'], 'passed')
        self.assertEqual(report['apiMode'], 'local-sample')
        self.assertEqual([item['path'] for item in report['apiRequests']], [
            '/api/documents', '/api/documents', '/api/documents', '/api/documents/doc-017',
        ])
        self.assertEqual(report['apiRequests'][1]['query']['name'], '接入')
        self.assertEqual(report['apiRequests'][2]['query']['page'], '2')
        self.assertIn('--config', launch.call_args.args[0])
        self.assertTrue(any(str(argument).endswith('vite.sample-api.config.ts') for argument in launch.call_args.args[0]))
        self.assertIn('sample_api_check.cjs', calls[1][0][-1])
        self.assertIn("'/api':", proxy_config_text[0])
        self.assertTrue(all(not call[1]['cwd'].exists() for call in calls))

    def test_local_sample_api_mode_rejects_non_b_layout_before_processes(self):
        execute, launch = Mock(), Mock()
        report = self.runner(run=execute, launch=launch)(document_spec('table-drawer'), api_mode='local-sample')
        self.assertEqual((report['result'], report['stage']), ('blocked', 'template'))
        execute.assert_not_called()
        launch.assert_not_called()

    def test_invalid_api_mode_is_rejected_before_processes(self):
        execute, launch = Mock(), Mock()
        report = self.runner(run=execute, launch=launch)(self.spec, api_mode='https://example.invalid')
        self.assertEqual((report['result'], report['stage']), ('blocked', 'template'))
        execute.assert_not_called()
        launch.assert_not_called()

    def test_repair_fixture_rejects_non_b_layout_before_processes(self):
        execute = Mock()
        report = self.runner(run=execute)(document_spec('table-drawer'), fixture='long-name-overflow')
        self.assertEqual((report['result'], report['stage']), ('blocked', 'template'))
        execute.assert_not_called()

    def test_template_drift_is_blocked_before_launching_any_process(self):
        run = Mock()
        report = self.runner(run=run)(self.spec, build_project_hash='0' * 64)
        self.assertEqual((report['result'], report['stage']), ('blocked', 'template'))
        run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
