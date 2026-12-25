import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from evals.deepseek_trial import APPROVED_HASHES, INPUT_SUMMARIES, MODEL
from runner import release_preflight as preflight
from runner import release_checks as checks


class UnifiedAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('builtins.print'))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.audit = self.root / 'history.jsonl'
        self.enterContext(patch.object(checks, 'AUDIT_PATH', self.audit))
        self.probe = self.enterContext(patch.object(preflight, 'docker_preflight', return_value={'result': 'passed'}))

    def prepare_batch(self):
        def workbench(folder, *tools):
            checks.write_json(folder / 'checkpoints.json', {key: {'ok': True} for key in ('T03', 'T07', 'T10', 'T13')})
            return {}

        self.enterContext(patch.object(preflight, 'require_browser_tools'))
        self.enterContext(patch.object(preflight, 'check_workbench', side_effect=workbench))
        return {name: self.enterContext(patch.object(preflight, name, return_value={})) for name in (
            'check_api', 'check_repair', 'check_sample', 'check_export', 'review_history', 'run_acceptance')}

    def run_cli(self, *flags):
        argv = ['preflight', '--npm-cache', 'missing', '--playwright-path', '.', '--chrome', '.', *flags]
        with patch('sys.argv', argv), patch.object(preflight, 'ROOT', self.root), \
                patch.object(preflight.subprocess, 'check_output', side_effect=['', 'abc123']):
            return preflight.main()

    def test_public_runs_fourteen_cases_without_reading_even_existing_history(self):
        def layout(folder, *args):
            if folder.name == 'B':
                checks.write_json(folder / 'checkpoints.json', {key: {'ok': True} for key in ('T06', 'T05', 'T04')})
            return {'recordsSha256': 'same', 'widths': checks.WIDTHS}

        self.audit.write_text('not a valid archive', encoding='utf-8')
        jobs = self.prepare_batch()
        with patch.object(preflight, 'check_layout', side_effect=layout) as layouts:
            self.assertEqual(self.run_cli('--public'), 0)
        jobs['review_history'].assert_not_called()
        self.probe.assert_called_once()
        self.assertEqual(layouts.call_count, 2)
        self.assertEqual(jobs['check_repair'].call_count, 2)
        folder, = (self.root / 'artifacts/release-preflight').iterdir()
        self.assertFalse((folder / 'T14').exists())
        cases = json.loads((folder / 'results.json').read_text(encoding='utf-8'))
        self.assertEqual(list(cases), [f'T{i:02}' for i in range(1, 14)] + ['T15'])
        self.assertTrue(all(case['result'] == 'passed' for case in cases.values()))
        environment = json.loads((folder / 'environment.json').read_text(encoding='utf-8'))
        self.assertEqual(environment['command'], './Test-OfflineRelease.ps1 -Public')
        self.assertEqual(environment['excludedCases'], ['T14'])
        self.assertEqual(environment['modelCalls'], 0)

    def test_public_returns_nonzero_when_cache_is_missing(self):
        with patch.object(preflight, 'check_api', return_value={}), patch.object(preflight, 'review_history') as review:
            self.assertEqual(self.run_cli('--public'), 1)
        review.assert_not_called()
        self.probe.assert_not_called()
        folder, = (self.root / 'artifacts/release-preflight').iterdir()
        cases = json.loads((folder / 'results.json').read_text(encoding='utf-8'))
        self.assertNotIn('T14', cases)
        self.assertEqual(cases['T12']['result'], 'blocked')
        self.assertEqual(cases['T15']['result'], 'blocked')

    def test_public_and_full_are_mutually_exclusive_before_creating_evidence(self):
        with patch('sys.stderr') as stderr, self.assertRaises(SystemExit) as error:
            self.run_cli('--public', '--full')
        self.assertEqual(error.exception.code, 2)
        self.assertIn('not allowed with argument', str(stderr.write.call_args))
        self.assertFalse((self.root / 'artifacts').exists())

    def test_preflight_blocks_only_docker_dependents_once(self):
        jobs = self.prepare_batch()
        self.probe.return_value = {'result': 'blocked', 'stage': 'image', 'summary': 'Docker image missing'}
        with patch.object(preflight, 'check_layout') as layout:
            cases = preflight.run_cases(self.root, self.root, self.root, self.root, full=True)
        self.probe.assert_called_once()
        layout.assert_not_called()
        for name in ('check_sample', 'check_repair', 'check_export'):
            jobs[name].assert_not_called()
        for key, case in cases.items():
            if key in ('T03', 'T04', 'T05', 'T06', 'T08', 'T09', 'T11', 'T12'):
                self.assertEqual(case['result'], 'blocked', key)
                self.assertIn('Docker image missing', case['reason'])
            else:
                self.assertEqual(case['result'], 'passed', key)
        self.assertEqual(cases['T03']['parts']['workbench']['result'], 'passed')
        for key in ('T04', 'T05', 'T06', 'T08', 'T11', 'T12'):
            self.assertEqual(cases[key]['evidence'], 'docker-preflight.json')

    def test_healthy_probe_still_requires_all_full_batch_checks(self):
        jobs = self.prepare_batch()

        def layout(folder, cache, playwright, chrome, kind):
            if kind == 'split':
                checks.write_json(folder / 'checkpoints.json', {key: {'ok': True} for key in ('T04', 'T05', 'T06')})
            return {'recordsSha256': 'same', 'widths': list(checks.WIDTHS)}

        with patch.object(preflight, 'check_layout', side_effect=layout) as layouts:
            cases = preflight.run_cases(self.root, self.root, self.root, self.root, full=True)
        self.probe.assert_called_once()
        self.assertEqual(layouts.call_count, 2)
        self.assertTrue(all(item['result'] == 'passed' for item in cases.values()), cases)
        for name, job in jobs.items():
            self.assertEqual(job.call_count, 2 if name == 'check_repair' else 1, name)

    def test_cli_timeout_after_successful_probe_stops_further_builds(self):
        jobs = self.prepare_batch()
        with patch.object(checks, 'DockerBuild') as build, patch.object(checks, 'BrowserCheck') as browser:
            build.return_value.return_value = {'result': 'blocked', 'stage': 'timeout', 'exitCode': None,
                                               'summary': 'Docker CLI timeout'}
            cases = preflight.run_cases(self.root, self.root, self.root, self.root, full=True)
        self.probe.assert_called_once()
        build.return_value.assert_called_once()
        browser.assert_not_called()
        for name in ('check_sample', 'check_repair', 'check_export'):
            jobs[name].assert_not_called()
        self.assertIn('Docker CLI timeout', cases['T12']['reason'])
        self.assertEqual(cases['T15']['result'], 'passed')
        evidence = json.loads((self.root / 'docker-preflight.json').read_text(encoding='utf-8'))
        self.assertEqual(evidence['runtimeBlock']['source'], 'A')

    def test_browser_block_is_not_a_shared_docker_error(self):
        jobs = self.prepare_batch()
        with patch.object(preflight, 'check_layout', side_effect=checks.Blocked('Chrome timeout')) as layout:
            cases = preflight.run_cases(self.root, self.root, self.root, self.root, full=True)
        self.probe.assert_called_once()
        self.assertEqual(layout.call_count, 2)
        self.assertEqual(cases['T08']['reason'], 'Chrome timeout')
        self.assertEqual(cases['T08']['evidence'], 'B')
        jobs['check_export'].assert_called_once()

    def test_per_build_errors_do_not_disable_docker(self):
        jobs = self.prepare_batch()
        with patch.object(checks, 'DockerBuild') as build:
            build.return_value.side_effect = [
                {'result': 'failed', 'stage': 'typecheck', 'summary': 'type error', 'exitCode': 21},
                {'result': 'blocked', 'stage': 'timeout', 'summary': 'inner timeout', 'exitCode': 124}]
            cases = preflight.run_cases(self.root, self.root, self.root, self.root, full=True)
        self.probe.assert_called_once()
        self.assertEqual(cases['T03']['result'], 'failed')
        self.assertEqual(cases['T08']['result'], 'blocked')
        self.assertEqual(jobs['check_repair'].call_count, 2)
        self.assertEqual(cases['T12']['result'], 'passed')

    def test_repair_and_sample_propagate_only_docker_infrastructure_errors(self):
        build = {'stage': 'docker', 'result': 'blocked', 'exitCode': 125, 'summary': 'Docker unavailable'}
        with patch.object(checks, 'RepairExercise') as exercise, patch.object(checks, 'run_drill') as sample:
            exercise.return_value.run.return_value = {'status': 'blocked', 'stopReason': 'build_blocked',
                                                       'revisions': [{'build': build}]}
            sample.return_value = {'build': build, 'browser': None}
            with self.assertRaises(checks.DockerBlocked):
                checks.check_repair(self.root, self.root, self.root, self.root, 'long-name-overflow')
            with self.assertRaises(checks.DockerBlocked):
                checks.check_sample(self.root, self.root, self.root, self.root)
        with self.assertRaises(checks.Blocked) as caught:
            checks.require_pass(build)
        self.assertNotIsInstance(caught.exception, checks.DockerBlocked)

    def test_missing_cache_and_history_do_not_skip_contract_or_api(self):
        with patch.object(preflight, 'check_api', return_value={'tests': 9}), \
                patch.object(checks, 'DockerBuild') as build:
            cases = preflight.run_cases(self.root, self.root / 'missing', self.root, self.root, full=True)
        build.assert_not_called()
        self.assertEqual(list(cases), [f'T{i:02}' for i in range(1, 16)])
        self.assertEqual(cases, json.loads((self.root / 'results.json').read_text(encoding='utf-8')))
        for key, case in cases.items():
            self.assertEqual(case['result'], 'passed' if key in ('T01', 'T02') else 'blocked', key)
        self.assertEqual(cases['T14']['mode'], 'historical_review')
        self.assertEqual(cases['T14']['modelCalls'], 0)
        self.assertFalse(self.audit.exists())

    def test_layout_build_must_pass_before_browser(self):
        for result, error in [('failed', AssertionError), ('blocked', checks.Blocked)]:
            with self.subTest(result=result), patch.object(checks, 'DockerBuild') as build, \
                    patch.object(checks, 'BrowserCheck') as browser:
                build.return_value.return_value = {'result': result, 'summary': result}
                with self.assertRaises(error):
                    checks.check_layout(self.root, self.root, self.root, self.root, 'split')
                browser.assert_not_called()

    def test_shared_flow_only_passes_completed_checkpoints(self):
        ids = ('T03', 'T10', 'T07', 'T13')
        completed = {'T03': {'choice': 'B'}}
        results = checks.group_results(ids, {'result': 'failed', 'reason': 'SSE'}, completed)
        self.assertEqual([results[k]['result'] for k in ids], ['passed', 'failed', 'not_run', 'not_run'])
        incomplete = checks.group_results(ids, {'result': 'passed'}, completed)
        self.assertFalse(any(incomplete[k]['result'] == 'passed' for k in ids[1:]))
        blocked = checks.group_results(ids, {'result': 'blocked', 'reason': 'Chrome'}, {})
        self.assertTrue(all(v['result'] == 'blocked' for v in blocked.values()))

    def test_corrupt_workbench_evidence_does_not_abort_other_cases(self):
        def corrupt(folder, *tools):
            (folder / 'checkpoints.json').write_text('{', encoding='utf-8')
            return {}

        with patch.object(preflight, 'check_api', return_value={}), \
                patch.object(preflight, 'require_browser_tools'), \
                patch.object(preflight, 'check_workbench', side_effect=corrupt), \
                patch.object(preflight, 'check_layout', side_effect=checks.Blocked('Docker unavailable')), \
                patch.object(preflight, 'check_repair', side_effect=checks.Blocked('Docker unavailable')), \
                patch.object(preflight, 'check_sample', return_value={}), \
                patch.object(preflight, 'check_export', return_value={}), \
                patch.object(preflight, 'run_acceptance', return_value={'result': 'passed'}):
            cases = preflight.run_cases(self.root, self.root, self.root, self.root, full=True)
        self.assertEqual(cases['T07']['result'], 'blocked')
        self.assertIn('checkpoints', cases['T07']['reason'])
        self.assertEqual(cases['T15']['result'], 'passed')

    def test_incorrect_field_source_is_rejected(self):
        spec = checks.document_spec('split')
        spec['fieldSources']['id'] = spec['fieldSources']['name']
        with patch.object(checks, 'document_spec', return_value=spec), self.assertRaises(AssertionError):
            checks.check_contract(self.root)

    def test_wrong_repair_stop_or_missing_screenshot_never_passes(self):
        with patch.object(checks, 'RepairExercise') as exercise:
            for reason in ('build_failed', 'max_attempts', 'repeated_failure'):
                exercise.return_value.run.return_value = {'status': 'stopped', 'attempts': 1,
                                                         'stopReason': reason, 'revisions': []}
                with self.subTest(reason=reason), self.assertRaises(AssertionError):
                    checks.check_repair(self.root, self.root, self.root, self.root, 'unrepairable-overflow')

    def test_sample_api_failed_build_is_not_environment_block(self):
        report = {'status': 'blocked', 'build': {'result': 'failed', 'summary': 'typecheck'}, 'browser': None}
        with patch.object(checks, 'run_drill', return_value=report), self.assertRaisesRegex(AssertionError, 'typecheck'):
            checks.check_sample(self.root, self.root, self.root, self.root)

    def history(self):
        rows = []
        for i, (stage, tools, inputs, outputs) in enumerate([
            ('design', ['inspect_contract', 'propose_variants'], 401, 33), ('edit', ['render_revision'], 375, 17)
        ]):
            rows.append(dict(stage=stage, status='pending', requestSha256=APPROVED_HASHES[i],
                             inputSummary=INPUT_SUMMARIES[i]))
            rows.append(dict(stage=stage, status='accepted', tool=tools[-1], inputTokens=inputs, outputTokens=outputs,
                             peakMicroCny=inputs * 2 + outputs * 8, toolTrace=[
                                 dict(tool=tool, input=INPUT_SUMMARIES[i], result='B split') for tool in tools]))
        rows[1]['recommendation'] = 'B'
        rows.append(dict(status='passed', layout='split', emphasizeFailure=True, peakMicroCny=1952))
        return [dict(row, model=MODEL, timestamp='2026-12-18T05:55:29+00:00') for row in rows]

    def test_history_is_read_only_and_distinct_from_current_calls(self):
        content = '\n'.join(map(json.dumps, self.history())).encode()
        self.audit.write_bytes(content)
        with patch('evals.deepseek_trial.run_trial') as trial, patch('evals.deepseek_trial.load_deepseek_api_key') as key:
            report = checks.review_history(self.root)
        self.assertEqual((report['inputTokens'], report['outputTokens']), (776, 50))
        self.assertEqual(self.audit.read_bytes(), content)
        trial.assert_not_called()
        key.assert_not_called()

    def test_history_must_match_published_usage_even_if_cost_is_consistent(self):
        rows = self.history()
        rows[1].update(inputTokens=402, peakMicroCny=1068)
        rows[-1]['peakMicroCny'] = 1954
        self.audit.write_text('\n'.join(map(json.dumps, rows)), encoding='utf-8')
        with self.assertRaises(AssertionError):
            checks.review_history(self.root)

    def test_invalid_history_cannot_pass(self):
        for index, field, value in [(0, 'requestSha256', 'wrong'), (1, 'toolTrace', []), (3, 'inputTokens', 0),
                                    (3, 'stage', 'design'), (4, 'emphasizeFailure', False), (4, 'peakMicroCny', 4)]:
            rows = self.history()
            rows[index][field] = value
            self.audit.write_text('\n'.join(map(json.dumps, rows)), encoding='utf-8')
            with self.subTest(field=field), self.assertRaises(AssertionError):
                checks.review_history(self.root)
