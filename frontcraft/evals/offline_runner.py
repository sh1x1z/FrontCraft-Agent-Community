"""Run the fixed offline jobs, keeping assertion outcomes separate from task metrics."""

import json
from pathlib import Path
from time import monotonic

from evals.offline_extended import CHECKS as EXTENDED_CHECKS
from evals.offline_summary import EXTENDED_MANIFEST, summarize
from runner.build import docker_preflight
from runner.release_checks import Blocked, DockerBlocked, require, write_json
from runner.release_preflight import attempt


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'evals/scenarios.json'
DOCUMENTS = ('basic-documents', 'long-name', 'empty-list')
CASES = (*DOCUMENTS, 'ambiguous-status', 'edit-preserving-query', 'ticket-migration')
FAULTS = ('long-name-overflow', 'unrepairable-overflow')


class Job:
    def __init__(self, case_id, fixture=None):
        self.case_id = case_id
        self.fixture = fixture
        self.name = fixture or case_id
        self.needs_build = case_id != 'ambiguous-status' and case_id not in EXTENDED_CHECKS
        self.record = {
            'source': 'fault_injection' if fixture else 'fixture', 'strategy': 'C' if fixture else 'B',
            'caseId': case_id, 'repeat': FAULTS.index(fixture) + 1 if fixture else 1,
            'firstBuild': 'not_run', 'finalBuild': 'not_run', 'firstTask': 'not_run', 'finalTask': 'not_run',
            'repairAttempted': False,
        }

    def build(self, result):
        if self.record['firstBuild'] == 'not_run':
            self.record['firstBuild'] = result
        self.record['finalBuild'] = result

    def finish(self, outcome):
        if self.needs_build and self.record['firstBuild'] == 'not_run':
            self.build(outcome)
        for stage in ('firstTask', 'finalTask'):
            if self.record[stage] == 'not_run':
                self.record[stage] = outcome


def case_ids(suite):
    if suite == 'baseline':
        return set(CASES)
    if suite == 'extended':
        return set(EXTENDED_CHECKS)
    raise ValueError(f'Unknown evaluation suite: {suite}')


def jobs_for(case, *, suite='baseline'):
    expected = case_ids(suite)
    if case is not None and (suite != 'baseline' or case not in expected):
        raise ValueError('Single-case selection requires a known baseline case ID')
    path = EXTENDED_MANIFEST if suite == 'extended' else MANIFEST
    manifest = json.loads(path.read_text(encoding='utf-8'))
    ids = [item['id'] for item in manifest]
    if sorted(ids) != sorted(expected):
        raise ValueError(f'Scenario manifest does not match the {suite} suite')
    jobs = []
    for item in manifest:
        if case is not None and case != item['id']:
            continue
        if not item['checks'] or not item['inputs']:
            raise ValueError(f"Missing checks or inputs: {item['id']}")
        for name in item['inputs']:
            path = (ROOT / name).resolve()
            if Path(name).is_absolute() or not path.is_relative_to(ROOT) or not path.is_file():
                raise ValueError(f'Invalid scenario input: {name}')
        jobs.append(Job(item['id']))
    if suite == 'baseline' and case is None:
        jobs.extend(Job('long-name', fixture) for fixture in FAULTS)
    return jobs


def run_batch(output, tools, execute, case=None, *, suite='baseline'):
    jobs = jobs_for(case, suite=suite)
    scenario_ids = case_ids(suite)
    results, records = [], []
    docker = None
    probe = output / 'docker-preflight.json'

    def checked(folder, *paths):
        nonlocal docker
        if job.case_id in DOCUMENTS:
            if docker is None:
                docker = docker_preflight()
                write_json(probe, docker)
            block = docker.get('runtimeBlock', docker)
            if block['result'] == 'blocked':
                raise Blocked(block['summary'])
        try:
            details = execute(job, folder, paths)
        except DockerBlocked as error:
            docker['runtimeBlock'] = {'result': 'blocked', 'source': job.name, 'summary': str(error)}
            write_json(probe, docker)
            raise
        if job.needs_build:
            require(job.record['finalBuild'] == 'passed', 'Missing successful build')
        return {'details': details}

    for job in jobs:
        folder = output / 'evidence' / job.name
        started = monotonic()
        outcome = attempt(folder, checked, tools if job.needs_build else None)
        seconds = round(monotonic() - started, 3)
        job.finish(outcome['result'])
        records.append(job.record)
        results.append({'caseId': job.case_id, 'fixture': job.fixture, 'seconds': seconds,
                        'evidence': folder.relative_to(output).as_posix(), **outcome})
        summarize(records, scenario_ids)
        write_json(output / 'records.json', records)
        write_json(output / 'results.json', results)
        print(f"{job.name} {outcome['result']} ({seconds}s)", flush=True)
    return results
