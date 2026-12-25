import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from evals import offline_runner as runner
from evals.offline_summary import summarize
from runner.release_checks import DockerBlocked


class OfflineRunnerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.tools = (self.root,) * 3
        self.enterContext(patch('builtins.print'))
        self.tools_check = self.enterContext(patch('runner.release_preflight.require_browser_tools'))
        self.probe = self.enterContext(patch.object(runner, 'docker_preflight', return_value={'result': 'passed'}))

    def read(self, filename):
        return json.loads((self.root / filename).read_text(encoding='utf-8'))

    @staticmethod
    def success(job, folder, tools):
        if job.case_id != 'ambiguous-status':
            job.build('passed')
        if job.fixture:
            job.record.update(firstTask='failed', repairAttempted=True)
            if job.fixture == 'unrepairable-overflow':
                job.record['finalTask'] = 'failed'
        return {'checked': True}

    def test_batch_keeps_faults_separate_and_expected_stop_is_not_repaired(self):
        execute = Mock(side_effect=self.success)
        results = runner.run_batch(self.root, self.tools, execute)
        self.assertEqual(execute.call_count, 8)
        self.probe.assert_called_once()
        self.assertTrue(all(item['result'] == 'passed' for item in results))
        self.assertEqual(results, self.read('results.json'))
        for item in results:
            self.assertGreaterEqual(item['seconds'], 0)
            self.assertTrue((self.root / item['evidence']).is_dir())
        records = self.read('records.json')
        self.assertEqual(len(records), 8)
        self.assertEqual([item['fixture'] for item in results[-2:]], ['long-name-overflow', 'unrepairable-overflow'])
        groups = summarize(records, set(runner.CASES))
        self.assertEqual(groups['fixture']['B']['firstBuild']['denominator'], 5)
        self.assertEqual(groups['fixture']['B']['finalTask']['passed'], 6)
        self.assertEqual(groups['fault_injection']['C']['repair'], {'passed': 1, 'denominator': 2, 'rate': 0.5})

    def test_single_api_has_no_browser_or_build_requirement(self):
        results = runner.run_batch(self.root, self.tools, self.success, 'ambiguous-status')
        self.assertEqual(len(results), 1)
        self.tools_check.assert_not_called()
        self.probe.assert_not_called()
        row, = self.read('records.json')
        self.assertEqual((row['firstBuild'], row['finalBuild'], row['finalTask']), ('not_run', 'not_run', 'passed'))

    def test_single_long_name_does_not_add_faults_or_other_cases(self):
        runner.run_batch(self.root, self.tools, self.success, 'long-name')
        row, = self.read('records.json')
        self.assertEqual((row['caseId'], row['source']), ('long-name', 'fixture'))

    def test_invalid_case_or_missing_or_external_input_cannot_launch(self):
        execute = Mock()
        with self.assertRaises(ValueError):
            runner.run_batch(self.root, self.tools, execute, '../outside')
        manifest = self.root / 'scenarios.json'
        for value in ('not-a-real-input', '../README.md', str(manifest)):
            cases = json.loads(runner.MANIFEST.read_text(encoding='utf-8'))
            cases[0]['inputs'] = [value]
            manifest.write_text(json.dumps(cases), encoding='utf-8')
            with self.subTest(value=value), patch.object(runner, 'MANIFEST', manifest), self.assertRaises(ValueError):
                runner.run_batch(self.root, self.tools, execute)
        execute.assert_not_called()
        self.probe.assert_not_called()

    def test_docker_block_does_not_block_host_or_api_and_next_batch_probes_again(self):
        self.probe.side_effect = [{'result': 'blocked', 'summary': 'image missing'}, {'result': 'passed'}]
        results = runner.run_batch(self.root, self.tools, self.success)
        self.assertEqual([r['caseId'] for r in results if r['result'] == 'passed'],
                         ['ambiguous-status', 'edit-preserving-query', 'ticket-migration'])
        self.assertEqual(self.read('records.json')[0]['firstBuild'], 'blocked')
        retry = self.root / 'retry'
        retry.mkdir()
        result, = runner.run_batch(retry, self.tools, self.success, 'empty-list')
        self.assertEqual(result['result'], 'passed')
        self.assertEqual(self.probe.call_count, 2)

    def test_runtime_docker_failure_stops_only_remaining_docker_jobs(self):
        def execute(job, folder, tools):
            if job.case_id == 'basic-documents':
                raise DockerBlocked('Docker unavailable')
            return self.success(job, folder, tools)

        results = runner.run_batch(self.root, self.tools, execute)
        self.assertEqual(results[2]['result'], 'blocked')
        self.assertEqual(results[5]['result'], 'passed')
        self.assertIn('Docker unavailable', self.read('docker-preflight.json')['runtimeBlock']['summary'])

    def test_failed_or_blocked_browser_keeps_passed_build_and_continues(self):
        def execute(job, folder, tools):
            if job.case_id in ('empty-list', 'basic-documents'):
                job.build('passed')
            if job.case_id == 'empty-list':
                raise AssertionError('empty state missing')
            if job.case_id == 'basic-documents':
                raise TimeoutError('chrome')
            return self.success(job, folder, tools)

        results = runner.run_batch(self.root, self.tools, execute)
        rows = self.read('records.json')
        self.assertEqual((rows[0]['firstBuild'], rows[0]['firstTask']), ('passed', 'blocked'))
        self.assertEqual((rows[3]['finalBuild'], rows[3]['finalTask']), ('passed', 'failed'))
        self.assertIn('empty state missing', results[3]['reason'])
        self.assertEqual(rows[5]['finalTask'], 'passed')

    def test_success_without_a_required_build_is_rejected(self):
        result, = runner.run_batch(self.root, self.tools, Mock(return_value={}), 'basic-documents')
        self.assertEqual(result['result'], 'failed')
        row, = self.read('records.json')
        self.assertEqual((row['firstBuild'], row['finalTask']), ('failed', 'failed'))

    def test_extended_suite_runs_only_its_cases_without_browser_or_docker(self):
        execute = Mock(return_value={})
        results = runner.run_batch(self.root, self.tools, execute, suite='extended')
        self.assertEqual([item['caseId'] for item in results], [
            'missing-status-labels', 'undocumented-status', 'missing-status-enum',
            'combined-document-query', 'document-detail-lookup', 'latest-build-export-gate',
            'filtered-page-past-end', 'duplicate-status-filter', 'nullable-failure-detail',
            'project-scoped-request-key', 'reconnect-stale-event-header', 'restored-revision-export-gate',
            'ticket-records-object', 'ticket-total-array', 'ticket-pagination-string',
            'ticket-detail-missing-binding', 'ticket-optional-reason-omitted', 'ticket-nested-subject-source',
            'ticket-select-without-enum', 'ticket-vendor-json-response',
            'stale-decision-retry', 'concurrent-run-retry', 'cancelled-run-new-key',
            'active-run-export-switch', 'export-bytes-after-restart', 'document-page-size-limit',
            'document-name-case-insensitive', 'ticket-operation-parameter-ref',
            'ticket-alternate-success-response', 'ticket-detail-placeholder-retry', 'concurrent-revision-edit',
            'cancel-waiting-run-isolation', 'inactive-run-edit-gate', 'revision-events-replay',
            'edited-revision-zip', 'document-timestamp-tie-pages',
        ])
        self.assertTrue(all(item['result'] == 'passed' and item['fixture'] is None for item in results))
        self.tools_check.assert_not_called()
        self.probe.assert_not_called()
        records = self.read('records.json')
        group = summarize(records, {item['caseId'] for item in results})['fixture']['B']
        self.assertEqual(group['finalTask']['passed'], 36)
        self.assertEqual(group['firstBuild']['not_run'], 36)
        self.assertEqual(group['finalBuild']['denominator'], 0)
        self.assertEqual(group['repair']['denominator'], 0)

    def test_extended_selection_cannot_mix_with_single_case(self):
        with self.assertRaises(ValueError):
            runner.jobs_for('ambiguous-status', suite='extended')
        with self.assertRaises(ValueError):
            runner.jobs_for(None, suite='unknown')
