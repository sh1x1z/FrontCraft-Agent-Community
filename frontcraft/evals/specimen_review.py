"""Review detail loading, retry and withdrawal with fixed offline candidates."""

from collections import Counter
from pathlib import Path
from threading import Lock

from evals import review_runtime as runtime


def make_api(fixture):
    responses = {f'/specimens/{sample_id}': replies for sample_id, replies in fixture['responses'].items()}
    attempts = Counter()
    lock = Lock()

    def respond(path):
        if path not in responses:
            return None
        replies = responses[path]
        with lock:
            reply = replies[min(attempts[path], len(replies) - 1)]
            attempts[path] += 1
        return reply['status'], reply['body']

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
    expected_steps = fixture['expectedSteps']
    if [step['step'] for step in steps] != [step['step'] for step in expected_steps]:
        return [*failed, 'step-order']
    for observed, expected in zip(steps, expected_steps):
        for field in ('heading', 'message', 'note', 'retry'):
            if observed[field] != expected[field]:
                failed.append(f"{expected['step']}:{field}")
    return failed


CASE = runtime.ReviewCase(
    case_id='specimen-detail',
    title='模拟第 03 题 · 样本详情撤回与重试离线评审',
    output_prefix='specimen',
    files=Path(__file__).with_suffix(''),
    control='retry-withdrawn',
    mutation=("v-if=\"state === 'temporary'\"", "v-if=\"state === 'temporary' || state === 'withdrawn'\""),
    make_api=make_api,
    judge=judge,
    control_failures=('withdrawn:retry',),
)


def main(argv=None):
    return runtime.review_cli(CASE, argv)


if __name__ == '__main__':
    raise SystemExit(main())
