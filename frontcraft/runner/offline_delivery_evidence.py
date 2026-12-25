"""Bind fixed child reports to the current offline invocation, not to an older batch."""

from collections import Counter
import json
from pathlib import Path

from evals.offline_runner import CASES, FAULTS
from evals.review_batch import CASES as REVIEW_CASES


SUBDIRS = {'public': 'release-preflight', 'evaluation': 'evaluations', 'reviews': 'review-batches'}
CHILD_STATES = {'passed', 'failed', 'blocked', 'not_run', 'error'}
PUBLIC_IDS = {f'T{index:02}' for index in range(1, 16) if index != 14}


def batch_root(group, root, output):
    return output / 'ticket' if group == 'ticket' else root / 'artifacts' / SUBDIRS[group]


def conclusion(statuses):
    states = set(statuses)
    if 'failed' in states or 'error' in states:
        return 'failed'
    if 'blocked' in states:
        return 'blocked'
    if states == {'passed'}:
        return 'passed'
    return 'partial'


def check_statuses(statuses):
    counts = dict(Counter(statuses))
    if not counts or not counts.keys() <= CHILD_STATES:
        raise ValueError('Missing or unknown child result')
    return conclusion(counts), counts


def index_batch(group, log, root, output, prior, identity, code):
    paths = [Path(line[len('Evidence: '):]) for line in log.splitlines() if line.startswith('Evidence: ')]
    if len(paths) != 1:
        raise ValueError('Missing or ambiguous evidence directory')
    folder = paths[0]
    expected_parent = batch_root(group, root, output)
    if not folder.is_absolute() or folder.parent != expected_parent or folder.resolve() != folder or folder in prior:
        raise ValueError('Evidence directory is not a new batch for this group')
    reports = []

    def document(name, expected_type=dict):
        path = (folder / name).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            raise FileNotFoundError(f'Missing batch evidence: {name}')
        reports.append(path.relative_to(root).as_posix())
        if path.suffix == '.json':
            value = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(value, expected_type):
                raise ValueError(f'Unexpected format for batch evidence: {name}')
            return value

    if group in ('public', 'evaluation'):
        info = document('environment.json')
        if (info.get('head') != identity['head'] or info.get('dirty') is not identity['dirty']
                or info.get('modelCalls') != 0):
            raise ValueError('Child checkout metadata does not match the current run')
        results = document('results.json', dict if group == 'public' else list)
        if group == 'public':
            if set(results) != PUBLIC_IDS or info.get('excludedCases') != ['T14']:
                raise ValueError('Public batch does not have the 14 required cases')
            result, counts = check_statuses(row['result'] for row in results.values())
        else:
            expected = {(case, None) for case in CASES} | {('long-name', name) for name in FAULTS}
            identities = {(row['caseId'], row['fixture']) for row in results}
            if info.get('case') is not None or info.get('suite', 'baseline') != 'baseline' or (
                    identities != expected or len(results) != len(expected)):
                raise ValueError('Expected the complete default evaluation batch')
            document('summary.json')
            document('records.json', list)
            document('report.md')
            result, counts = check_statuses(row['result'] for row in results)
    elif group == 'reviews':
        summary = document('summary.json')
        rows = summary['cases']
        if (summary.get('source') != 'synthetic-review-batch' or summary.get('modelCalls') != 0
                or [(row['module'], row['caseId']) for row in rows] != [(f'evals.{m}', key) for m, key in REVIEW_CASES]):
            raise ValueError('Expected the fixed six-case review batch')
        document('report.md')
        result, counts = check_statuses(row['result'] for row in rows)
        if result != summary['result'] or any(summary['counts'].get(key) != counts.get(key, 0)
                                                for key in ('passed', 'failed', 'blocked', 'error')):
            raise ValueError('Review totals do not match the six cases')
        for (module, case), row in zip(REVIEW_CASES, rows, strict=True):
            if row['result'] == 'error':
                continue
            observed = document(f'{module}/report.json')
            if (observed.get('source') != 'synthetic-review-drill' or observed.get('caseId') != case
                    or observed.get('result') != row['result'] or observed.get('modelCalls') != 0):
                raise ValueError('Review case evidence mismatch')
    else:
        report = document('report.json')
        if report.get('modelCalls') != 0:
            raise ValueError('Expected offline ticket evidence')
        result, counts = check_statuses([report['result']])
        if result == 'passed':
            if report.get('stage') != 'done' or 'restarted' not in report.get('workbench', {}):
                raise ValueError('Missing completed ticket recovery evidence')
            for name in ('workbench-prepare.json', 'workbench-resume.json', 'standalone-browser.json',
                         'frontcraft-tickets-b-split.zip', 'restored-ticket.zip'):
                document(name)
    expected_codes = {'passed': 0, 'failed': 1, 'blocked': 2 if group == 'ticket' else 1}
    if expected_codes.get(result) != code:
        raise ValueError('Report status and command exit code disagree')
    return {'result': result, 'batch': folder.name, 'evidence': folder.relative_to(root).as_posix(),
            'reports': reports, 'counts': counts}
