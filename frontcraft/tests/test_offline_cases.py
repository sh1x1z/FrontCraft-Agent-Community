import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from evals import offline_cases as cases
from evals.offline_runner import Job
from runner.release_checks import Blocked, write_json


class OfflineCasesTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.tools = (self.folder,) * 3

    def test_document_build_failure_stops_before_browser(self):
        with patch.object(cases, 'DockerBuild') as build, patch.object(cases, 'BrowserCheck') as browser:
            build.return_value.return_value = {'result': 'failed', 'summary': 'typecheck'}
            job = Job('empty-list')
            with self.assertRaisesRegex(AssertionError, 'typecheck'):
                cases.execute(job, self.folder, self.tools)
        browser.assert_not_called()
        self.assertEqual(job.record['firstBuild'], 'failed')

    def test_document_requires_independent_case_evidence_and_matching_hash(self):
        with patch.object(cases, 'DockerBuild') as build, patch.object(cases, 'BrowserCheck') as browser:
            build.return_value.return_value = {'result': 'passed', 'summary': 'ok', 'projectHash': 'trusted'}
            for observed in ('other', 'trusted'):
                browser.return_value.return_value = {'result': 'passed', 'summary': 'ok', 'projectHash': observed}
                with self.subTest(observed=observed), self.assertRaises(AssertionError):
                    cases.execute(Job('basic-documents'), self.folder, self.tools)
            self.assertEqual(browser.return_value.call_args.kwargs['build_project_hash'], 'trusted')

    def test_stopped_repair_does_not_turn_final_task_into_success(self):
        job = Job('long-name', 'unrepairable-overflow')
        revision = {'build': {'result': 'passed'}, 'browser': {'result': 'failed'}}
        write_json(self.folder / 'report.json', {'attempts': 1, 'revisions': [revision, revision]})
        with patch.object(cases, 'check_repair', return_value={'status': 'stopped', 'stopReason': 'repeated_failure'}):
            cases.execute(job, self.folder, self.tools)
        job.finish('passed')
        self.assertEqual(job.record['firstTask'], 'failed')
        self.assertEqual(job.record['finalTask'], 'failed')
        self.assertTrue(job.record['repairAttempted'])

    def test_blocked_second_build_keeps_first_failure(self):
        job = Job('long-name', 'long-name-overflow')
        write_json(self.folder / 'report.json', {'attempts': 1, 'revisions': [
            {'build': {'result': 'passed'}, 'browser': {'result': 'failed'}}, {'build': {'result': 'blocked'}}]})
        with patch.object(cases, 'check_repair', side_effect=Blocked('timeout')), self.assertRaises(Blocked):
            cases.execute(job, self.folder, self.tools)
        job.finish('blocked')
        self.assertEqual([job.record[k] for k in ('firstBuild', 'firstTask', 'finalBuild', 'finalTask')],
                         ['passed', 'failed', 'blocked', 'blocked'])

    def test_host_browser_failure_does_not_erase_successful_build(self):
        for name, func, filename in [('ticket-migration', 'run_acceptance', 'ticket-build.json'),
                                     ('edit-preserving-query', 'check_workbench', 'workbench-build.json')]:
            job = Job(name)
            write_json(self.folder / filename, {'result': 'passed'})
            with self.subTest(name=name), patch.object(cases, func, side_effect=AssertionError('browser failed')), \
                    self.assertRaisesRegex(AssertionError, 'browser failed'):
                cases.execute(job, self.folder, self.tools)
            job.finish('failed')
            self.assertEqual((job.record['firstBuild'], job.record['firstTask']), ('passed', 'failed'))

    def test_edit_requires_t07_not_just_workbench_success(self):
        write_json(self.folder / 'workbench-build.json', {'result': 'passed'})
        write_json(self.folder / 'checkpoints.json', {'T03': {'choice': 'B'}})
        with patch.object(cases, 'check_workbench', return_value={}), self.assertRaises(AssertionError):
            cases.execute(Job('edit-preserving-query'), self.folder, self.tools)

    def test_ticket_requires_matching_detail_evidence(self):
        write_json(self.folder / 'ticket-build.json', {'result': 'passed'})
        report = {'result': 'passed', 'build': 'passed', 'ticketKey': 'TCK-105'}
        with patch.object(cases, 'run_acceptance', return_value=report), self.assertRaises(AssertionError):
            cases.execute(Job('ticket-migration'), self.folder, self.tools)

    def test_repair_evidence_failure_cannot_count_as_success(self):
        job = Job('long-name', 'long-name-overflow')
        write_json(self.folder / 'report.json', {'attempts': 1, 'revisions': [
            {'build': {'result': 'passed'}, 'browser': {'result': result}} for result in ('failed', 'passed')]})
        with patch.object(cases, 'check_repair', side_effect=AssertionError('bad screenshot')), self.assertRaises(AssertionError):
            cases.execute(job, self.folder, self.tools)
        job.finish('failed')
        self.assertEqual(job.record['finalTask'], 'failed')
