import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from evals.observation_review import judge, paired_result, run_review


ROWS = [
    ['obs-41', 'NGC 7000', '未定义（r）'],
    ['obs-42', 'M81', '待排期'],
    ['obs-43', 'M82', '已归档'],
]
API_REQUEST = {'method': 'GET', 'path': '/observation-requests', 'status': 200}


def observation():
    return {'rows': deepcopy(ROWS), 'requests': [API_REQUEST.copy()],
            'externalRequests': [], 'pageErrors': [], 'settled': True}


class ObservationReviewTests(unittest.TestCase):
    def test_approved_rows_and_local_request_pass(self):
        self.assertEqual(judge(observation(), ROWS), [])

    def test_case_normalization_fails_only_the_unknown_status(self):
        observed = observation()
        observed['rows'][0][2] = '待排期'
        self.assertEqual(judge(observed, ROWS), ['status:obs-41'])

    def test_rows_are_matched_by_id_not_display_order(self):
        observed = observation()
        observed['rows'].reverse()
        self.assertEqual(judge(observed, ROWS), [])

    def test_rejects_missing_rows_duplicate_ids_and_wrong_targets(self):
        for rows in (ROWS[1:], [ROWS[0], ROWS[0], ROWS[1]], [ROWS[0], ROWS[1], ['obs-43', '', '已归档']]):
            with self.subTest(rows=rows):
                observed = observation()
                observed['rows'] = rows
                self.assertTrue(judge(observed, ROWS))

    def test_rejects_external_attempts_wrong_method_errors_and_unsettled_page(self):
        for field, invalid, check in (
            ('requests', [{**API_REQUEST, 'method': 'POST'}], 'local-request'),
            ('requests', [{**API_REQUEST, 'path': '/observation-requests?test=true'}], 'local-request'),
            ('requests', [], 'local-request'),
            ('requests', [API_REQUEST, API_REQUEST], 'local-request'),
            ('externalRequests', ['https://example.invalid/labels'], 'external-request'),
            ('pageErrors', ['Example error'], 'page-error'),
            ('settled', False, 'loading'),
        ):
            with self.subTest(field=field, invalid=invalid):
                observed = observation()
                observed[field] = invalid
                self.assertEqual(judge(observed, ROWS), [check])

    def test_pair_passes_only_for_clean_positive_and_precise_negative(self):
        positive = {'result': 'passed', 'failedChecks': []}
        negative = {'result': 'failed', 'failedChecks': ['status:obs-41']}
        self.assertEqual(paired_result(positive, negative), 'passed')
        self.assertEqual(paired_result(positive, positive), 'failed')
        self.assertEqual(paired_result(negative, negative), 'failed')
        self.assertEqual(paired_result(positive, {**negative, 'failedChecks': ['status:obs-41', 'page-error']}), 'failed')
        self.assertEqual(paired_result(positive, {**negative, 'result': 'blocked'}), 'blocked')
        self.assertEqual(paired_result({'result': 'not_run', 'failedChecks': []}, negative), 'failed')

    def test_failed_second_build_prevents_both_browser_runs(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        output = root / 'evidence'
        output.mkdir()
        (root / 'package.json').touch()
        chrome = root / 'chrome'
        chrome.touch()
        calls = []

        def run_tool(command, project, environment, evidence, stage, timeout):
            calls.append(stage)
            if calls == ['install', 'build']:
                (project / 'dist').mkdir()
                (project / 'dist/index.html').touch()
            return 1 if len(calls) == 3 else 0

        with patch('evals.review_runtime.shutil.which', side_effect=lambda name: name), \
                patch('evals.review_runtime.run_logged', side_effect=run_tool), \
                patch('evals.review_runtime.observe') as browser:
            report = run_review(output, {}, root, root, chrome)
        browser.assert_not_called()
        self.assertEqual(calls, ['install', 'build', 'build'])
        self.assertEqual(report['result'], 'failed')
        self.assertEqual(report['candidates']['reference']['build'], 'passed')
        self.assertEqual(report['candidates']['case-normalization']['build'], 'failed')
        self.assertEqual({row['result'] for row in report['candidates'].values()}, {'not_run'})

    def test_missing_browser_tools_block_without_building(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        with patch('evals.review_runtime.build_candidates') as build:
            report = run_review(root, {}, root, root, root / 'missing-chrome')
        build.assert_not_called()
        self.assertEqual(report['result'], 'blocked')
        self.assertEqual({row['build'] for row in report['candidates'].values()}, {'not_run'})
