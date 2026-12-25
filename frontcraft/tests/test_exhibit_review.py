from copy import deepcopy
import json
from pathlib import Path
import unittest
from urllib.parse import urlencode

from evals.exhibit_review import FAILURE_CHECKS, exhibit_response, judge, paired_result


FIXTURE = json.loads((Path(__file__).resolve().parents[1] / 'evals/exhibit_review/fixture.json').read_bytes())


def request(page, hall=None):
    # Browser query order need not match the fixture declaration.
    query = {'limit': '2', 'page': str(page)}
    if hall is not None:
        query = {'hall': hall, **query}
    return {'method': 'GET', 'path': '/exhibits?' + urlencode(query), 'status': 200}


def observation():
    steps = deepcopy(FIXTURE['expectedSteps'])
    for step in steps:
        step.update(request=request(step['page'], step.pop('hall', None)), settled=True)
    return {'steps': steps, 'requests': [step['request'].copy() for step in steps], 'pageErrors': [],
            'externalRequests': []}


class ExhibitReviewTests(unittest.TestCase):
    def test_filters_before_slicing_and_keeps_the_filtered_total(self):
        status, page = exhibit_response('/exhibits?hall=B&page=3&limit=2', FIXTURE['items'])
        self.assertEqual(status, 200)
        self.assertEqual(page, {'total': 5, 'items': [{'id': 'ex-27', 'name': '木纹', 'hall': 'B'}]})
        status, page = exhibit_response('/exhibits?limit=2&page=1', FIXTURE['items'])
        self.assertEqual(status, 200)
        self.assertEqual(page['total'], 7)
        self.assertEqual([item['id'] for item in page['items']], ['ex-21', 'ex-22'])

    def test_unfiltered_request_must_omit_hall_and_duplicate_parameters_are_invalid(self):
        for suffix in ('page=1&limit=2&hall=', 'page=1&page=1&limit=2', 'page=0&limit=2',
                       'page=1&limit=1', 'page=1&limit=2&hall=C', 'page=1&limit=2&extra=x'):
            with self.subTest(suffix=suffix):
                self.assertEqual(exhibit_response('/exhibits?' + suffix, FIXTURE['items'])[0], 400)
        self.assertIsNone(exhibit_response('/not-an-exhibit-endpoint', FIXTURE['items']))

    def test_reference_matches_all_seven_checkpoints(self):
        self.assertEqual(judge(observation(), FIXTURE['expectedSteps']), [])

    def test_unfiltered_tail_has_precise_request_total_and_visible_row_failures(self):
        observed = observation()
        for index, rows in ((4, [['ex-23', '蕨叶'], ['ex-24', '硅石']]),
                            (5, [['ex-25', '珊瑚'], ['ex-26', '雪晶']])):
            step = observed['steps'][index]
            step.update(request=request(step['page']), total=7, rows=rows)
            observed['requests'][index] = step['request'].copy()
        self.assertEqual(judge(observed, FIXTURE['expectedSteps']), list(FAILURE_CHECKS))

    def test_browser_steps_must_agree_with_the_actual_server_log(self):
        observed = observation()
        observed['requests'].append(request(1))
        self.assertEqual(judge(observed, FIXTURE['expectedSteps']), ['request-log'])

    def test_missing_checkpoint_and_page_state_do_not_pass(self):
        observed = observation()
        observed['steps'][3]['page'] = 3
        self.assertEqual(judge(observed, FIXTURE['expectedSteps']), ['filter-b:page'])
        observed['steps'].pop()
        self.assertIn('step-order', judge(observed, FIXTURE['expectedSteps']))

    def test_predefined_control_does_not_accept_unrelated_errors_or_blocking(self):
        reference = {'result': 'passed', 'failedChecks': []}
        control = {'result': 'failed', 'failedChecks': list(FAILURE_CHECKS)}
        self.assertEqual(paired_result(reference, control), 'passed')
        self.assertEqual(paired_result(reference, reference), 'failed')
        self.assertEqual(paired_result(reference, {**control, 'result': 'blocked'}), 'blocked')
        self.assertEqual(paired_result(reference, {**control, 'failedChecks': ['page-error']}), 'failed')
