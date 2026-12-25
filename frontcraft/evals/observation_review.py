"""Review the fixed observation-status candidate and its negative control."""

from functools import partial
from pathlib import Path

from evals import review_runtime as runtime


API = '/observation-requests'


def judge(observation, expected_rows):
    failed = []
    if not observation['settled']:
        failed.append('loading')
    if observation['pageErrors']:
        failed.append('page-error')
    if observation['externalRequests']:
        failed.append('external-request')
    if observation['requests'] != [{'method': 'GET', 'path': API, 'status': 200}]:
        failed.append('local-request')
    rows = observation['rows']
    if any(len(row) != 3 for row in rows):
        return [*failed, 'row-shape']
    actual = {row[0]: row[1:] for row in rows}
    if len(actual) != len(rows) or set(actual) != {row[0] for row in expected_rows}:
        return [*failed, 'row-ids']
    for request_id, target, status in expected_rows:
        if actual[request_id][0] != target:
            failed.append(f'target:{request_id}')
        if actual[request_id][1] != status:
            failed.append(f'status:{request_id}')
    return failed


def api_response(path, fixture):
    return (200, fixture['response']) if path == API else None


CASE = runtime.ReviewCase(
    case_id='observation-status',
    title='模拟第 01 题 · 离线评审',
    output_prefix='observation',
    files=Path(__file__).with_suffix(''),
    control='case-normalization',
    mutation=('labels.get(phase)', 'labels.get(phase.toUpperCase())'),
    make_api=lambda fixture: partial(api_response, fixture=fixture),
    judge=lambda observation, fixture: judge(observation, fixture['expectedRows']),
    control_failures=('status:obs-41',),
)


def paired_result(reference, control):
    return runtime.paired_result(reference, control, CASE.control_failures)


def run_review(output, fixture, npm_cache, playwright, chrome):
    return runtime.run_review(CASE, output, fixture, npm_cache, playwright, chrome)


def main(argv=None):
    return runtime.review_cli(CASE, argv)


if __name__ == '__main__':
    raise SystemExit(main())
