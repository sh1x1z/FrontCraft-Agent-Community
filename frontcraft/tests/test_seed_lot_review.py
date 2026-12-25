from copy import deepcopy
import json
from unittest import TestCase

from evals.review_runtime import paired_result
from evals.seed_lot_review import CASE, judge, make_api


FIXTURE = json.loads((CASE.files / 'fixture.json').read_bytes())


def observation():
    steps = deepcopy(FIXTURE['expectedSteps'])
    for step in steps:
        step.update(pageText='种子批次', detailText='批次详情')
    return {'steps': steps, 'requests': deepcopy(FIXTURE['expectedRequests']),
            'pageErrors': [], 'externalRequests': [], 'stoppedAt': None}


class SeedLotReviewTests(TestCase):
    def test_api_uses_alternate_list_fixture_then_empty_without_sharing_state(self):
        api = make_api(FIXTURE)
        status, payload = api('/seed-lots')
        self.assertEqual(status, 200)
        self.assertEqual([(lot['lotNo'], lot['quantity']) for lot in payload['payload']['lots']],
                         [('seed-88', 0), ('seed-89', 12)])
        self.assertEqual(api('/seed-lots/seed-88'), (200, {
            'lotNo': 'seed-88', 'cultivar': '荞麦', 'quantity': 0, 'storage': {'cabinet': '柜-独立'},
        }))
        self.assertEqual(api('/seed-lots/seed-89'), (404, {'code': 'LOT_NOT_FOUND'}))
        self.assertEqual(api('/seed-lots'), (200, {'payload': {'lots': []}}))
        self.assertEqual(make_api(FIXTURE)('/seed-lots'), (200, payload))
        self.assertIsNone(api('/unrelated'))

    def test_rejects_wrong_detail_path_or_order(self):
        observed = observation()
        observed['requests'][1]['path'] = '/seed-lots/seed-01'
        self.assertEqual(judge(observed, FIXTURE), ['request-sequence'])
        observed['requests'] = list(reversed(FIXTURE['expectedRequests']))
        self.assertEqual(judge(observed, FIXTURE), ['request-sequence'])

    def test_accepts_zero_and_rejects_placeholder_as_exact_control_failure(self):
        observed = observation()
        self.assertEqual(judge(observed, FIXTURE), [])
        observed['steps'][0]['quantities'][0] = '—'
        failures = judge(observed, FIXTURE)
        self.assertEqual(failures, ['list:quantities'])
        self.assertEqual(paired_result({'result': 'passed', 'failedChecks': []},
                                       {'result': 'failed', 'failedChecks': failures},
                                       CASE.control_failures), 'passed')

    def test_requires_missing_notice_and_no_stale_storage_even_outside_detail_fields(self):
        observed = observation()
        observed['steps'][2].update(messages=[], detailText='批次详情\n柜-独立')
        self.assertEqual(judge(observed, FIXTURE), ['missing:messages', 'missing:stale-storage'])

    def test_requires_empty_notice_and_detects_legacy_document_copy(self):
        observed = observation()
        observed['steps'][3].update(messages=[], pageText='文档管理')
        observed['steps'][2]['pageText'] = '文件名'
        self.assertEqual(judge(observed, FIXTURE), ['missing:legacy-copy', 'empty:messages', 'empty:legacy-copy'])

    def test_stopped_or_unfinished_run_does_not_pass(self):
        observed = observation()
        observed['steps'].pop()
        observed['stoppedAt'] = 'empty'
        self.assertEqual(judge(observed, FIXTURE), ['step-order', 'interaction:empty'])
