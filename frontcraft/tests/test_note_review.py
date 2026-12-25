from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evals.note_review import CASE, judge, judge_baseline, make_api
from evals.review_runtime import paired_result, run_review


FIXTURE = json.loads((CASE.files / 'fixture.json').read_bytes())
NOTE = next(item['note'] for item in FIXTURE['items'] if item['id'] == 'rec-03')


def observation():
    return {'state': deepcopy(FIXTURE['expectedState']), 'requests': deepcopy(FIXTURE['expectedRequests']),
            'pageErrors': [], 'externalRequests': [], 'viewport': [1280, 800],
            'summaryLines': [1, 1], 'detailLines': [[0], [1], [2, 3, 4]],
            'detailText': NOTE, 'selectedSummary': NOTE,
            'detailOverflow': False, 'pageOverflow': False}


class NoteReviewTests(unittest.TestCase):
    def test_filters_before_paginating_and_detail_returns_same_note(self):
        api = make_api(FIXTURE)
        status, response = api('/inspections?page=2&limit=2&status=PENDING_REVIEW')
        self.assertEqual(status, 200)
        self.assertEqual(response['total'], 5)
        self.assertEqual([item['id'] for item in response['items']], ['rec-03', 'rec-04'])
        status, detail = api('/inspections/rec-03')
        self.assertEqual(status, 200)
        self.assertEqual(detail['note'], response['items'][0]['note'])
        self.assertEqual(detail['note'], '甲段\n乙段\n' + 'Z' * 220)

    def test_checks_fixture_state_and_request_order(self):
        observed = observation()
        observed['state']['selected'] = 'rec-04'
        observed['requests'].reverse()
        self.assertEqual(judge(observed, FIXTURE), ['request-sequence', 'state:selected'])

    def test_requires_explicit_breaks_and_detects_both_overflows(self):
        observed = observation()
        observed.update(detailLines=[[0], [0], [0, 1, 2]], detailOverflow=True, pageOverflow=True)
        self.assertEqual(judge(observed, FIXTURE), ['detail-breaks', 'detail-overflow', 'page-overflow'])
        observed.update(detailLines=[[0], [1], [2]], detailOverflow=False, pageOverflow=False)
        self.assertEqual(judge(observed, FIXTURE), ['detail-wrap'])

    def test_preserving_the_detail_is_not_enough_when_summary_wraps(self):
        reference = observation()
        self.assertEqual(judge(reference, FIXTURE), [])
        control = {**reference, 'summaryLines': [6, 1]}
        self.assertEqual(judge(control, FIXTURE), ['summary-wrap'])

    def test_baseline_requires_working_interaction_and_unformatted_note(self):
        # Collapsed whitespace can still move the unbroken token as a whole to a new line.
        baseline = {**observation(), 'detailLines': [[0], [0], [1]], 'detailOverflow': True}
        self.assertEqual(judge_baseline(baseline, FIXTURE), [])
        self.assertEqual(judge_baseline(observation(), FIXTURE), ['baseline-detail'])
        baseline['requests'].pop()
        self.assertEqual(judge_baseline(baseline, FIXTURE), ['request-sequence'])

    def test_three_way_result_requires_a_valid_baseline_and_exact_control(self):
        accepted = {'result': 'passed', 'failedChecks': []}
        rejected = {'result': 'failed', 'failedChecks': ['summary-wrap']}
        self.assertEqual(paired_result(accepted, rejected, CASE.control_failures, baseline=accepted), 'passed')
        self.assertEqual(paired_result(accepted, rejected, CASE.control_failures, baseline=rejected), 'failed')
        self.assertEqual(paired_result(accepted, rejected, CASE.control_failures,
                                       baseline={'result': 'blocked'}), 'blocked')
        self.assertEqual(paired_result(accepted, accepted, CASE.control_failures, baseline=accepted), 'failed')

    def test_third_build_failure_prevents_all_browser_runs(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        output = root / 'output'
        output.mkdir()
        (root / 'package.json').touch()
        chrome = root / 'chrome'
        chrome.touch()
        calls = []

        def run_tool(command, project, environment, evidence, stage, timeout):
            calls.append(stage)
            if len(calls) in (2, 3):
                (project / 'dist').mkdir()
                (project / 'dist/index.html').touch()
            return 1 if len(calls) == 4 else 0

        with patch('evals.review_runtime.shutil.which', side_effect=lambda name: name), \
                patch('evals.review_runtime.run_logged', side_effect=run_tool), \
                patch('evals.review_runtime.observe') as browser:
            report = run_review(CASE, output, FIXTURE, root, root, chrome)
        browser.assert_not_called()
        self.assertEqual(calls, ['install', 'build', 'build', 'build'])
        self.assertEqual(report['result'], 'failed')
        self.assertEqual([item['build'] for item in report['candidates'].values()], ['passed', 'passed', 'failed'])
        self.assertEqual({item['result'] for item in report['candidates'].values()}, {'not_run'})
        for name in ('reference', 'shared-wrap'):
            self.assertIn('--- baseline/src/App.vue', (output / name / 'source.diff').read_text(encoding='utf-8'))
