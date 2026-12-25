"""Collect independent evidence for the fixed development scenarios."""

import json

from evals import offline_extended
from evals.offline_runner import DOCUMENTS
from generator import document_spec
from runner.browser import BrowserCheck
from runner.build import DockerBuild
from runner.release_checks import check_repair, require, require_build, require_pass, write_json
from runner.release_preflight import check_api, check_workbench
from runner.ticket_migration_drill import run_acceptance


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _document(job, folder, cache, playwright, chrome):
    spec = document_spec('split')
    build = DockerBuild(cache)(spec)
    write_json(folder / 'build.json', build)
    job.build(build['result'])
    require_build(build)
    checkpoints = folder / 'checkpoints.json'
    browser = BrowserCheck(cache, folder, playwright, chrome=chrome, checkpoints=checkpoints)(
        spec, build_project_hash=build['projectHash'], evaluation=job.case_id)
    write_json(folder / 'browser.json', browser)
    require_pass(browser)
    require(browser['projectHash'] == build['projectHash'], 'Browser build mismatch')
    require(checkpoints.is_file() and _read(checkpoints).get(job.case_id), 'Missing scenario checkpoint')
    return {'browserVersion': browser['browserVersion'], 'checkpoint': job.case_id}


def _repair(job, folder, tools):
    path = folder / 'report.json'
    try:
        details = check_repair(folder, *tools, job.fixture)
    finally:
        # Preserve the first failure even if the next build or evidence check is blocked.
        if path.is_file():
            report = _read(path)
            first, last = report['revisions'][0], report['revisions'][-1]
            job.build(first['build']['result'])
            job.build(last['build']['result'])
            job.record.update(firstTask=first.get('browser', first['build'])['result'],
                              repairAttempted=report['attempts'] > 0)
    require(path.is_file(), 'Missing repair report')
    job.record['finalTask'] = last['browser']['result']
    return {**details, 'browserVersion': last['browser'].get('browserVersion')}


def execute(job, folder, tools):
    if job.case_id in offline_extended.CHECKS:
        return offline_extended.execute(job.case_id, folder)
    if job.fixture:
        return _repair(job, folder, tools)
    if job.case_id in DOCUMENTS:
        return _document(job, folder, *tools)
    if job.case_id == 'ambiguous-status':
        return check_api(folder)

    edit = job.case_id == 'edit-preserving-query'
    marker = folder / ('workbench-build.json' if edit else 'ticket-build.json')
    try:
        report = (check_workbench if edit else run_acceptance)(folder, *tools)
    finally:
        if marker.is_file():
            job.build(_read(marker)['result'])
    require(job.record['finalBuild'] == 'passed', 'Missing host build evidence')
    if edit:
        checkpoints = _read(folder / 'checkpoints.json')
        change = checkpoints.get('T07', {})
        require(change.get('status') == 'FAILED' and change.get('page') == 2 and change.get('selectedId')
                and change.get('diff') and change.get('border') == ['1px', '4px', '1px'], 'Missing T07 evidence')
        return {'browserVersion': checkpoints['T03']['browserVersion'], 'checkpoint': 'T07'}
    require(report['result'] == 'passed' and report.get('ticketKey') == 'TCK-104'
            and report.get('detailStatuses') == [404, 200], 'Missing matching ticket query and retry evidence')
    return {'browserVersion': report['browserVersion'], 'ticketKey': report['ticketKey']}
