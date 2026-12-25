"""Review exhibit filtering and server-side pagination with fixed offline candidates."""

from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from evals import review_runtime as runtime


API = '/exhibits'
PAGE_SIZE = 2
FAILURE_CHECKS = tuple(f'{step}:{check}' for step in ('b-2', 'b-3') for check in ('request', 'total', 'rows'))


def exhibit_parameters(path):
    target = urlsplit(path)
    if target.path != API or target.scheme or target.netloc or target.fragment:
        return None
    try:
        query = parse_qs(target.query, keep_blank_values=True, strict_parsing=True)
        page_values = query.get('page', [])
        halls = query.get('hall', [None])
        if (set(query) - {'page', 'limit', 'hall'} or query.get('limit') != [str(PAGE_SIZE)]
                or len(page_values) != 1 or len(halls) != 1 or halls[0] not in (None, 'A', 'B')):
            return None
        page = page_values[0]
        if not page.isascii() or not page.isdecimal() or int(page) < 1:
            return None
        return int(page), halls[0]
    except ValueError:
        return None


def exhibit_response(path, items):
    if urlsplit(path).path != API:
        return None
    parameters = exhibit_parameters(path)
    if parameters is None:
        return 400, {'error': 'Invalid exhibit query'}
    page, hall = parameters
    matched = [item for item in items if hall is None or item['hall'] == hall]
    first = (page - 1) * PAGE_SIZE
    return 200, {'items': matched[first:first + PAGE_SIZE], 'total': len(matched)}


def judge(observation, expected_steps):
    failed = []
    if observation['pageErrors']:
        failed.append('page-error')
    if observation['externalRequests']:
        failed.append('external-request')
    steps = observation['steps']
    if observation['requests'] != [step['request'] for step in steps]:
        failed.append('request-log')
    if [step['step'] for step in steps] != [step['step'] for step in expected_steps]:
        return [*failed, 'step-order']
    for observed, expected in zip(steps, expected_steps):
        label = expected['step']
        request = observed['request']
        if not observed['settled']:
            failed.append(f'{label}:loading')
        if (request['method'] != 'GET' or request['status'] != 200
                or exhibit_parameters(request['path']) != (expected['page'], expected.get('hall'))):
            failed.append(f'{label}:request')
        for field in ('page', 'total', 'rows'):
            if observed[field] != expected[field]:
                failed.append(f'{label}:{field}')
    return failed


def api_response(path, fixture):
    return exhibit_response(path, fixture['items'])


CASE = runtime.ReviewCase(
    case_id='exhibit-pagination',
    title='模拟第 02 题 · 展区筛选与分页离线评审',
    output_prefix='exhibit',
    files=Path(__file__).with_suffix(''),
    control='dropped-hall',
    mutation=('void load(page.value + 1, hall.value)', "void load(page.value + 1, '')"),
    make_api=lambda fixture: partial(api_response, fixture=fixture),
    judge=lambda observation, fixture: judge(observation, fixture['expectedSteps']),
    control_failures=FAILURE_CHECKS,
)


def paired_result(reference, control):
    return runtime.paired_result(reference, control, CASE.control_failures)


def main(argv=None):
    return runtime.review_cli(CASE, argv)


if __name__ == '__main__':
    raise SystemExit(main())
