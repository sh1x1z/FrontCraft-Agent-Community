"""Review a detail-only note layout change using fixed offline candidates."""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from evals import review_runtime as runtime


API = '/inspections'
PAGE_SIZE = 2


def make_api(fixture):
    items = sorted(fixture['items'], key=lambda item: item['id'])
    by_id = {item['id']: item for item in items}

    def respond(path):
        target = urlsplit(path)
        if target.path.startswith(f'{API}/'):
            item = by_id.get(target.path.removeprefix(f'{API}/'))
            return (200, item) if item is not None and not target.query else (404, {'error': 'Unknown record'})
        if target.path != API:
            return None
        try:
            query = parse_qs(target.query, strict_parsing=True, keep_blank_values=True)
            page, = query.get('page', [])
            status, = query.get('status', [None])
            if (set(query) - {'page', 'limit', 'status'} or query.get('limit') != [str(PAGE_SIZE)]
                    or not page.isascii() or not page.isdecimal() or int(page) < 1
                    or status not in (None, 'PENDING_REVIEW', 'COMPLETED')):
                raise ValueError('Invalid inspection query')
            first = (int(page) - 1) * PAGE_SIZE
        except ValueError:
            return 400, {'error': 'Invalid inspection query'}
        matched = [item for item in items if status is None or item['status'] == status]
        return 200, {'items': matched[first:first + PAGE_SIZE], 'total': len(matched)}

    return respond


def interaction_failures(observation, fixture):
    failed = []
    if observation['pageErrors']:
        failed.append('page-error')
    if observation['externalRequests']:
        failed.append('external-request')
    if observation['viewport'] != [1280, 800]:
        failed.append('viewport')
    if observation['requests'] != fixture['expectedRequests']:
        failed.append('request-sequence')
    if stopped := observation.get('stoppedAt'):
        return [*failed, f'interaction:{stopped}']
    expected = fixture['expectedState']
    failed.extend(f'state:{key}' for key, value in expected.items() if observation['state'].get(key) != value)
    note = next(item['note'] for item in fixture['items'] if item['id'] == expected['selected'])
    if observation['detailText'] != note or observation['selectedSummary'] != note:
        failed.append('note-content')
    return failed


def judge(observation, fixture):
    failed = interaction_failures(observation, fixture)
    if observation.get('stoppedAt'):
        return failed
    if observation['summaryLines'] != [1, 1]:
        failed.append('summary-wrap')
    first, second, long = observation['detailLines']
    if not (len(first) == len(second) == 1 and long and first[0] < second[0] < long[0]):
        failed.append('detail-breaks')
    if len(long) < 2:
        failed.append('detail-wrap')
    if observation['detailOverflow']:
        failed.append('detail-overflow')
    if observation['pageOverflow']:
        failed.append('page-overflow')
    return failed


def judge_baseline(observation, fixture):
    failed = interaction_failures(observation, fixture)
    if observation.get('stoppedAt'):
        return failed
    if observation['summaryLines'] != [1, 1]:
        failed.append('summary-wrap')
    first, second, long = observation['detailLines']
    if not (first == second == [0] and len(long) == 1 and observation['detailOverflow']):
        failed.append('baseline-detail')
    return failed


CASE = runtime.ReviewCase(
    case_id='04',
    title='M4 · 模拟第 04 题：详情备注局部修改',
    output_prefix='note',
    files=Path(__file__).with_suffix(''),
    control='shared-wrap',
    mutation=(
        '.summary { margin: 8px 0 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }',
        '.summary { margin: 8px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }',
    ),
    make_api=make_api,
    judge=judge,
    control_failures=('summary-wrap',),
    reference_mutation=(
        '.detail-note { margin: 0; }',
        '.detail-note { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }',
    ),
    judge_baseline=judge_baseline,
)


if __name__ == '__main__':
    raise SystemExit(runtime.review_cli(CASE))
