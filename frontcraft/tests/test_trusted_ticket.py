import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from engine.task_runtime import TaskRuntime
from generator.migration_drill import project_files

FIXTURE = Path(__file__).resolve().parents[1] / 'examples/tickets'


def fixture(name):
    return json.loads((FIXTURE / name).read_text(encoding='utf-8-sig'))


class TrustedTicketTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runtime = TaskRuntime(Path(directory.name) / 'runtime.sqlite3')
        self.addCleanup(self.runtime.close)
        self.document = fixture('tickets.openapi.json')
        self.mapping = fixture('page-mapping.json')
        self.project = self.runtime.create_project('相同标题也不能作为资格')

    def run_contract(self, *, document=None, mapping=None, choice='B', request_key='one', project=None):
        project = project or self.project
        imported = self.runtime.import_contract(project['id'], document or self.document, mapping or self.mapping)
        run = self.runtime.start_run(project['id'], imported['id'], '固定 B', request_key, mode='fixed')
        if choice is None:
            return run
        return self.runtime.submit_decision(run['id'], 'layout-choice', 1, choice)

    def test_natural_language_presentation_patch_changes_only_ticket_page_copy(self):
        from engine.natural_language_spec import build_ticket_page_spec
        from engine.trusted_ticket import ticket_inputs
        from engine.contracts import parse_openapi_contract

        document, mapping = ticket_inputs()
        contract = parse_openapi_contract(document)
        spec = build_ticket_page_spec(contract, mapping, {"title": "Support inbox", "reasonLabel": "Resolution"})

        self.assertEqual(spec["layout"], "split")
        self.assertEqual(spec["page"]["title"], "Support inbox")
        self.assertEqual(spec["page"]["reasonLabel"], "Resolution")
        self.assertEqual(spec["bindings"], {"id": "ticketKey", "name": "subject", "status": "state",
                                             "updatedAt": "changedAt", "errorMessage": "resolution"})
        self.assertEqual(spec["api"], {"listPath": "/api/tickets", "detailPath": "/api/tickets/{id}"})
        self.assertEqual(spec["source"], {"listOperation": "listTickets", "detailOperation": "getTicket"})

    def test_natural_language_page_spec_rejects_unknown_or_unsafe_presentation_patch(self):
        from engine.natural_language_spec import build_ticket_page_spec
        from engine.trusted_ticket import ticket_inputs
        from engine.contracts import parse_openapi_contract

        document, mapping = ticket_inputs()
        contract = parse_openapi_contract(document)
        for patch in ({"api": "/other"}, {"title": "   "}, {"title": "x" * 81},
                      {"title": "line\nbreak"}, {}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                build_ticket_page_spec(contract, mapping, patch)

    def test_trusts_only_current_fixed_b_and_ignores_json_key_order(self):
        reordered = json.loads(json.dumps(self.document, sort_keys=True))
        first = self.run_contract(document=reordered)
        active = first['activeRevision']['id']
        self.assertTrue(self.runtime.ticket_delivery_eligible(active))
        other_candidate = next(candidate['id'] for candidate in first['candidates'] if candidate['layout'] == 'table-drawer')
        self.assertFalse(self.runtime.ticket_delivery_eligible(other_candidate))
        pending = self.run_contract(choice=None, request_key='pending')
        self.assertFalse(any(self.runtime.ticket_delivery_eligible(candidate['id']) for candidate in pending['candidates']))
        other = self.runtime.create_project('另一个项目')
        not_trusted = deepcopy(self.document)
        not_trusted['info']['title'] = '外部来源'
        second = self.run_contract(document=not_trusted, request_key='other-project', project=other)
        self.assertFalse(self.runtime.ticket_delivery_eligible(second['activeRevision']['id']))
        self.assertTrue(self.runtime.ticket_delivery_eligible(active))
        self.run_contract(document=not_trusted, request_key='replaces-first')
        self.assertFalse(self.runtime.ticket_delivery_eligible(active))

    def test_rejects_same_operations_with_different_contract_or_mapping(self):
        changed_contract = deepcopy(self.document)
        changed_contract['info']['version'] = '2.0.0'
        changed_mapping = deepcopy(self.mapping)
        changed_mapping['status_labels']['OPEN'] = '不同标签'
        claimed_delivery = {**self.mapping, 'ticketDelivery': True}
        for key, arguments in [('contract', {'document': changed_contract}), ('mapping', {'mapping': changed_mapping}),
                               ('forged-flag', {'mapping': claimed_delivery})]:
            with self.subTest(key=key):
                run = self.run_contract(request_key=key, **arguments)
                self.assertFalse(self.runtime.ticket_delivery_eligible(run['activeRevision']['id']))

    def test_assembled_files_are_the_same_as_independent_t15(self):
        from generator.migration_drill import ticket_project_files

        run = self.run_contract()
        spec = run['activeRevision']['spec']
        files = ticket_project_files(spec)
        self.assertEqual(files, project_files())
        self.assertIn('tickets.json', files)
        self.assertNotIn('documents.json', files)
        self.assertTrue(all(name in {'README.md', 'index.html', 'package.json', 'package-lock.json', 'tsconfig.json',
                                     'vite.config.ts', 'src/main.ts', 'src/App.vue', 'src/env.d.ts', 'tickets.json'} for name in files))
        self.assertIn('TCK-104', files['tickets.json'])
        spec['api']['listPath'] = 'https://example.invalid/tickets'
        with self.assertRaises(ValueError):
            ticket_project_files(spec)
