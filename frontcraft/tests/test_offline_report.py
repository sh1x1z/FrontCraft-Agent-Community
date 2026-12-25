import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from evals.offline_report import write_report
from evals.offline_runner import CASES, Job
from evals.offline_summary import summarize
from runner.release_checks import write_json


class OfflineReportTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.info = {'started': '2026-12-19', 'head': 'abc123', 'dirty': True, 'modelCalls': 0, 'seconds': 8}
        self.rows = []
        self.results = []

    def add(self, job, outcome, **extras):
        job.finish(outcome)
        self.rows.append(job.record)
        self.results.append({'caseId': job.case_id, 'fixture': job.fixture, 'seconds': 1.5, 'result': outcome,
                             'evidence': 'evidence/' + job.name, **extras})

    def render(self):
        write_json(self.folder / 'records.json', self.rows)
        write_report(self.folder, self.info, self.results)
        summary = json.loads((self.folder / 'summary.json').read_text(encoding='utf-8'))
        self.assertEqual(summary, summarize(self.rows, set(CASES)))
        return (self.folder / 'report.md').read_text(encoding='utf-8')

    def test_separate_groups_and_stopped_task(self):
        self.add(Job('ambiguous-status'), 'passed')
        for name, final in [('long-name-overflow', 'passed'), ('unrepairable-overflow', 'failed')]:
            job = Job('long-name', name)
            job.build('passed')
            job.record.update(firstTask='failed', finalTask=final, repairAttempted=True)
            self.add(job, 'passed', details={'attempts': 1, 'stopReason': 'repeated_failure' if final == 'failed' else None})
        text = self.render()
        for fragment in ('fixture / B', 'fault_injection / C', 'N/A', '1/2 (50.0%)', 'repeated_failure',
                         'evidence/unrepairable-overflow/', 'failed → failed', 'abc123', 'dirty=True'):
            self.assertIn(fragment, text)

    def test_blocked_and_failed_have_distinct_counts_and_reasons(self):
        self.add(Job('empty-list'), 'blocked', reason='offline cache missing')
        self.add(Job('basic-documents'), 'failed', reason='bad | selection\ntrace')
        text = self.render()
        for fragment in ('0/1 (0.0%)', 'blocked=1', 'failed=1', 'offline cache missing', r'bad \| selection'):
            self.assertIn(fragment, text)

    def test_missing_result_does_not_silently_truncate_evidence(self):
        self.add(Job('empty-list'), 'passed')
        self.results.clear()
        with self.assertRaises(ValueError):
            self.render()
