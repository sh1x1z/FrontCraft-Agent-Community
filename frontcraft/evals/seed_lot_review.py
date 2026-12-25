"""Review migration to a read-only second domain with fixed offline candidates."""

from pathlib import Path
from threading import Lock

from evals import review_runtime as runtime


API = '/seed-lots'
LEGACY_COPY = ('文档管理', '文件名')


def make_api(fixture):
    initial, empty = fixture['listResponses']
    list_served = False
    lock = Lock()
    details = {f'{API}/{lot_no}': detail for lot_no, detail in fixture['details'].items()}

    def respond(path):
        nonlocal list_served
        if path == API:
            with lock:
                payload = empty if list_served else initial
                list_served = True
            return 200, payload
        if path.startswith(f'{API}/'):
            detail = details.get(path)
            return (200, detail) if detail is not None else (404, {'code': 'LOT_NOT_FOUND'})
        return None

    return respond


def judge(observation, fixture):
    failed = []
    if observation['pageErrors']:
        failed.append('page-error')
    if observation['externalRequests']:
        failed.append('external-request')
    if observation['requests'] != fixture['expectedRequests']:
        failed.append('request-sequence')
    steps = observation['steps']
    expected = fixture['expectedSteps']
    if [step['step'] for step in steps] != [step['step'] for step in expected]:
        failed.append('step-order')
    if stopped := observation['stoppedAt']:
        failed.append(f'interaction:{stopped}')
    if 'step-order' in failed or stopped:
        return failed

    prior_storage = next(step['storage'] for step in expected if step['step'] == 'detail')
    for actual, target in zip(steps, expected):
        label = target['step']
        failed.extend(f'{label}:{key}' for key, value in target.items() if actual.get(key) != value)
        if label == 'missing' and prior_storage in actual['detailText']:
            failed.append(f'{label}:stale-storage')
        if any(copy in actual['pageText'] for copy in LEGACY_COPY):
            failed.append(f'{label}:legacy-copy')
    return failed


CASE = runtime.ReviewCase(
    case_id='seed-lot-migration',
    title='模拟第 05 题 · 种子批次第二域迁移离线评审',
    output_prefix='seed-lot',
    files=Path(__file__).with_suffix(''),
    control='zero-as-empty',
    mutation=('{{ lot.quantity }}', "{{ lot.quantity || '—' }}"),
    make_api=make_api,
    judge=judge,
    control_failures=('list:quantities',),
)


if __name__ == '__main__':
    raise SystemExit(runtime.review_cli(CASE))
