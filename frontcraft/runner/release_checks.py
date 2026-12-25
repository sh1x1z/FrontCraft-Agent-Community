"""Offline release assertions for the fixed document examples and archived T14 trial."""

import hashlib
import json
from pathlib import Path

from engine.contracts import parse_openapi_contract
from evals.deepseek_trial import (APPROVED_HASHES, AUDIT_PATH, INPUT_SUMMARIES, MODEL,
                                  PEAK_INPUT_MICRO_CNY, PEAK_OUTPUT_MICRO_CNY)
from generator import document_files, document_spec
from runner.browser import BrowserCheck, WIDTHS
from runner.build import DockerBuild
from runner.repair import RepairExercise
from runner.sample_api_drill import run_drill


ROOT = Path(__file__).resolve().parents[1]
# Per-request usage published in docs/m2-runtime.md for the single 2026-12-18 trial.
HISTORICAL_USAGE = {'design': (401, 33), 'edit': (375, 17)}


class Blocked(RuntimeError):
    """No acceptance conclusion is available in this environment."""


class DockerBlocked(Blocked):
    """The local Docker CLI or engine is unavailable for the rest of this batch."""


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def require_pass(report):
    if report['result'] == 'blocked':
        raise Blocked(report['summary'])
    require(report['result'] == 'passed', report['summary'])


def require_build(report):
    # Exit 124 is the sandbox's own build timeout, not a hung Docker client.
    stage, code = report.get('stage'), report.get('exitCode')
    if report['result'] == 'blocked' and (
            (stage == 'timeout' and code is None) or (stage == 'docker' and code in (None, 125))):
        raise DockerBlocked(report['summary'])
    require_pass(report)


def group_results(ids, run, completed):
    """A shared scenario stops on its first failed assertion; later checks did not run."""
    results = {}
    interrupted = False
    for key in ids:
        if completed.get(key):
            results[key] = {'result': 'passed', **completed[key]}
        elif run['result'] == 'blocked':
            results[key] = run
        elif run['result'] == 'passed':
            results[key] = {'result': 'failed', 'reason': f'Missing {key} checkpoint'}
        elif not interrupted:
            results[key] = run
            interrupted = True
        else:
            results[key] = {'result': 'not_run', 'reason': 'Earlier checkpoint failed'}
    if run['result'] != 'passed' and all(key in completed for key in ids):
        results[ids[-1]] = run
    return results


def check_contract(output):
    source = ROOT / 'examples/documents/documents.openapi.json'
    operations = parse_openapi_contract(json.loads(source.read_text(encoding='utf-8')))['operations']
    spec = document_spec('split')
    require(set(operations) == {'listDocuments', 'getDocument'}, 'Unexpected operations')
    for role, name in [('list', 'listDocuments'), ('detail', 'getDocument')]:
        operation = operations[name]
        require(operation['method'] == 'GET' and spec['source'][role + 'Operation'] == name and
                spec['operationSources'][role] == operation['source_pointer'] and
                spec['api'][role + 'Path'] == operation['path'], f'Invalid {role} source')
    listing = operations['listDocuments']
    fields = listing['response_schema']['properties']['items']['items']['properties']
    bindings = {'id', 'name', 'status', 'updatedAt', 'errorMessage'}
    require(spec['bindings'] == {key: key for key in bindings}, 'Invalid document bindings')
    for key in bindings:
        source = listing['response_schema_sources'][f'/properties/items/items/properties/{key}']
        detail_source = operations['getDocument']['response_schema_sources'][f'/properties/{key}']
        require(key in fields and spec['fieldSources'][key] == source == detail_source, f'Invalid {key} source')
    query = {p['name']: p['source_pointer'] for p in listing['parameters'] if p['in'] == 'query'}
    require([(f['field'], f['parameter'], f['sourcePointer']) for f in spec['filters']] ==
            [(key, key, query[key]) for key in ('name', 'status')], 'Invalid filter sources')
    detail = operations['getDocument']['parameters'][0]
    require(detail['name'] == spec['detail']['param'] == 'id' and detail['in'] == 'path' and detail['required']
            and detail['source_pointer'] and spec['detail']['source'] == 'getDocument', 'Invalid detail ID source')
    write_json(output / 'sources.json', {'spec': spec, 'detailParameter': detail, 'operations': {
        name: {'method': op['method'], 'path': op['path']} for name, op in operations.items()}})
    return {'evidence': 'sources.json'}


def review_history(output):
    if not AUDIT_PATH.is_file():
        raise Blocked('Missing archived t14-deepseek.jsonl; no model request permitted')
    content = AUDIT_PATH.read_bytes()
    rows = [json.loads(line) for line in content.splitlines()]
    require(len(rows) == 5 and all(r['model'] == MODEL and r['timestamp'] for r in rows), 'Invalid trial history')
    stages = []
    for index, (stage, tools) in enumerate([('design', ['inspect_contract', 'propose_variants']),
                                            ('edit', ['render_revision'])]):
        pending, accepted = rows[index * 2:index * 2 + 2]
        require(pending['stage'] == accepted['stage'] == stage and pending['status'] == 'pending' and
                accepted['status'] == 'accepted' and pending['requestSha256'] == APPROVED_HASHES[index] and
                pending['inputSummary'] == INPUT_SUMMARIES[index], f'Invalid {stage} request or outcome')
        trace = accepted['toolTrace']
        require(accepted['tool'] == tools[-1] and [t['tool'] for t in trace] == tools and
                all(t['input'] and t['result'] for t in trace), f'Incomplete {stage} tool trace')
        inputs, outputs = accepted['inputTokens'], accepted['outputTokens']
        require((inputs, outputs) == HISTORICAL_USAGE[stage] and
                accepted['peakMicroCny'] == inputs * PEAK_INPUT_MICRO_CNY + outputs * PEAK_OUTPUT_MICRO_CNY,
                f'Invalid {stage} usage')
        stages.append({'stage': stage, 'inputSummary': pending['inputSummary'], 'tools': tools,
                       'inputTokens': inputs, 'outputTokens': outputs, 'peakMicroCny': accepted['peakMicroCny']})
    totals = {key: sum(item[key] for item in stages) for key in ('inputTokens', 'outputTokens', 'peakMicroCny')}
    final = rows[-1]
    require(rows[1]['recommendation'] == 'B' and '/detail/emphasizeFailure' in rows[3]['toolTrace'][0]['input']
            and final['status'] == 'passed' and final['layout'] == 'split' and final['emphasizeFailure'] is True
            and final['peakMicroCny'] == totals['peakMicroCny'], 'Inconsistent historical trial result')
    write_json(output / 'review.json', {'mode': 'historical_review', 'modelCalls': 0, 'model': MODEL,
               'archive': AUDIT_PATH.name, 'sha256': hashlib.sha256(content).hexdigest(), 'stages': stages,
               'historicalResult': final, **totals})
    return {'evidence': 'review.json', **totals}


def check_layout(output, cache, playwright, chrome, layout):
    spec = document_spec(layout)
    build = DockerBuild(cache)(spec)
    write_json(output / 'build.json', build)
    require_build(build)
    checkpoints = output / 'checkpoints.json' if layout == 'split' else None
    browser = BrowserCheck(cache, output, playwright, chrome=chrome, checkpoints=checkpoints)(
        spec, build_project_hash=build['projectHash'])
    write_json(output / 'browser.json', browser)
    require_pass(browser)
    records = document_files(spec)['documents.json'].encode()
    return {'recordsSha256': hashlib.sha256(records).hexdigest(), 'layout': layout,
            'widths': [sample['width'] for sample in browser['viewports']]}


def check_repair(output, cache, playwright, chrome, fixture):
    drill = RepairExercise(DockerBuild(cache), BrowserCheck(cache, output, playwright, chrome=chrome))
    report = drill.run(document_spec('split'), fixture)
    write_json(output / 'report.json', report)
    if report['status'] == 'blocked':
        if report['stopReason'] == 'build_blocked':
            require_build(report['revisions'][-1]['build'])
        raise Blocked(report['stopReason'])
    repaired = fixture == 'long-name-overflow'
    expected = ('passed', None) if repaired else ('stopped', 'repeated_failure')
    require((report['status'], report['stopReason']) == expected and report['attempts'] == 1 and
            len(report['revisions']) == 2, f"Unexpected repair outcome: {report['status']} / {report['stopReason']}")
    for index, revision in enumerate(report['revisions']):
        require_pass(revision['build'])
        browser = revision['browser']
        require(browser['projectHash'] == revision['build']['projectHash'], 'Repair build mismatch')
        if index == 1 and repaired:
            require_pass(browser)
        else:
            require(browser['result'] == 'failed' and browser['step'] == 'viewport_390' and
                    browser['viewports'][-1]['overflow'] > 0, 'Missing 390px failure')
        require([sample['width'] for sample in browser['viewports']] == list(WIDTHS) and
                [item['path'].split('/')[-1] for item in browser['evidence']] == [f'{w}.png' for w in WIDTHS],
                'Incomplete viewport or screenshot evidence')
        for item in browser['evidence']:
            require(hashlib.sha256((output / item['path']).read_bytes()).hexdigest() == item['sha256'],
                    'Repair screenshot mismatch')
    return {'status': report['status'], 'stopReason': report['stopReason'], 'attempts': report['attempts']}


def check_sample(output, cache, playwright, chrome):
    report = run_drill(cache, playwright, output, chrome=chrome)
    write_json(output / 'report.json', report)
    require_build(report['build'])
    require_pass(report['browser'])
    require(report['browser']['apiMode'] == 'local-sample' and report['browser']['apiRequests'],
            'Missing local sample requests')
    return {'evidence': 'report.json', 'requests': len(report['browser']['apiRequests'])}
