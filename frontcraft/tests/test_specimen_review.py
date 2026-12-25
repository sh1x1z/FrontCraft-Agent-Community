from copy import deepcopy
import unittest

from evals.specimen_review import CASE, judge, make_api
from evals.review_runtime import paired_result


FIXTURE = {
    'responses': {
        'sample-01': [{'status': 200, 'body': {'id': 'sample-01', 'note': 'first note'}}],
        'sample-02': [{'status': 503, 'body': {'code': 'TEMPORARY'}},
                      {'status': 200, 'body': {'id': 'sample-02', 'note': None}}],
        'sample-03': [{'status': 410, 'body': {'code': 'WITHDRAWN'}}],
    },
    'expectedSteps': [
        {'step': 'detail', 'heading': 'one', 'message': '', 'note': 'first note', 'retry': False},
        {'step': 'loading', 'heading': 'two', 'message': 'loading', 'note': '', 'retry': False},
        {'step': 'temporary', 'heading': 'two', 'message': 'temporary', 'note': '', 'retry': True},
        {'step': 'recovered', 'heading': 'two', 'message': '', 'note': 'empty', 'retry': False},
        {'step': 'withdrawn', 'heading': 'three', 'message': 'withdrawn', 'note': '', 'retry': False},
    ],
    'expectedRequests': [
        {'method': 'GET', 'path': '/specimens/sample-01', 'status': 200},
        {'method': 'GET', 'path': '/specimens/sample-02', 'status': 503},
        {'method': 'GET', 'path': '/specimens/sample-02', 'status': 200},
        {'method': 'GET', 'path': '/specimens/sample-03', 'status': 410},
    ],
}


def observation():
    return {'steps': deepcopy(FIXTURE['expectedSteps']), 'requests': deepcopy(FIXTURE['expectedRequests']),
            'pageErrors': [], 'externalRequests': []}


class SpecimenReviewTests(unittest.TestCase):
    def test_api_attempts_restart_for_each_candidate_and_do_not_mutate_fixture(self):
        fixture = deepcopy(FIXTURE)
        reference, control = make_api(fixture), make_api(fixture)
        self.assertEqual(reference('/specimens/sample-02'), (503, {'code': 'TEMPORARY'}))
        self.assertEqual(reference('/specimens/sample-02'), (200, {'id': 'sample-02', 'note': None}))
        self.assertEqual(control('/specimens/sample-02'), (503, {'code': 'TEMPORARY'}))
        self.assertEqual(reference('/specimens/sample-01'), (200, {'id': 'sample-01', 'note': 'first note'}))
        self.assertEqual(reference('/specimens/sample-03'), (410, {'code': 'WITHDRAWN'}))
        self.assertEqual(reference('/specimens/sample-03'), (410, {'code': 'WITHDRAWN'}))
        self.assertIsNone(reference('/specimens/sample-02?changed=true'))
        self.assertEqual(fixture, FIXTURE)

    def test_all_steps_and_four_requests_pass(self):
        self.assertEqual(judge(observation(), FIXTURE), [])

    def test_rejects_stale_details_and_error_after_retry(self):
        observed = observation()
        observed['steps'][1]['note'] = 'first note'
        observed['steps'][3]['message'] = 'temporary'
        observed['steps'][3]['note'] = ''
        self.assertEqual(judge(observed, FIXTURE), ['loading:note', 'recovered:message', 'recovered:note'])

    def test_rejects_wrong_retry_target_double_retry_and_automatic_410_retry(self):
        for requests in (
            [*FIXTURE['expectedRequests'][:2], FIXTURE['expectedRequests'][0], FIXTURE['expectedRequests'][-1]],
            [*FIXTURE['expectedRequests'][:3], *FIXTURE['expectedRequests'][2:]],
            [*FIXTURE['expectedRequests'], FIXTURE['expectedRequests'][-1]],
        ):
            with self.subTest(requests=requests):
                observed = observation()
                observed['requests'] = requests
                self.assertEqual(judge(observed, FIXTURE), ['request-sequence'])

    def test_rejects_missing_loading_or_console_error_and_external_attempt(self):
        observed = observation()
        observed['steps'].pop(1)
        observed['pageErrors'] = ['script error']
        observed['externalRequests'] = ['https://example.invalid/']
        self.assertEqual(judge(observed, FIXTURE), ['page-error', 'external-request', 'step-order'])

    def test_control_passes_only_for_extra_retry_button_on_410(self):
        observed = observation()
        observed['steps'][-1]['retry'] = True
        failure = judge(observed, FIXTURE)
        self.assertEqual(failure, ['withdrawn:retry'])
        positive = {'result': 'passed', 'failedChecks': []}
        negative = {'result': 'failed', 'failedChecks': failure}
        self.assertEqual(paired_result(positive, negative, CASE.control_failures), 'passed')
        self.assertEqual(paired_result(positive, {**negative, 'result': 'blocked'}, CASE.control_failures), 'blocked')
        self.assertEqual(paired_result(positive, {**negative, 'failedChecks': [*failure, 'request-sequence']},
                                       CASE.control_failures), 'failed')
