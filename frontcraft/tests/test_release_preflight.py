import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from engine.task_runtime import _json
from generator import document_files, document_spec
from runner import release_preflight as preflight


class ReleasePreflightTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('builtins.print'))
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.probe = self.enterContext(patch.object(preflight, 'docker_preflight', return_value={'result': 'passed'}))

    def test_workbench_staging_preserves_relative_imports_and_only_copies_owned_fixtures(self):
        fixtures = ('examples/inspections/inspections.openapi.json', 'examples/inspections/page-mapping.json',
                    'examples/inspections/inspections.json', 'examples/tickets/tickets.json',
                    'examples/tickets/tickets.openapi.json', 'examples/tickets/page-mapping.json')
        with patch.object(preflight, 'build_project'):
            workbench = preflight.build_workbench(self.root, self.root)
        self.assertEqual(workbench, self.root / 'apps/workbench')
        self.assertTrue((workbench / 'src/ExternalContract.vue').is_file())
        staged = {path.relative_to(self.root).as_posix() for path in (self.root / 'examples').rglob('*') if path.is_file()}
        self.assertEqual(staged, set(fixtures))
        for filename in fixtures:
            self.assertEqual((self.root / filename).read_bytes(), (preflight.ROOT / filename).read_bytes())

    def test_absent_cache_blocks_browser_cases_but_not_api(self):
        with patch.object(preflight, 'check_api', return_value={'tests': 9}), \
                patch.object(preflight, 'check_export') as export, \
                patch.object(preflight, 'run_acceptance') as migration:
            cases = preflight.run_cases(self.root, self.root / 'missing', self.root, self.root)
        self.assertEqual(cases['T02']['result'], 'passed')
        for key in ('T12', 'T15'):
            self.assertEqual(cases[key]['result'], 'blocked')
            self.assertIn('cache', cases[key]['reason'])
        export.assert_not_called()
        migration.assert_not_called()
        self.probe.assert_not_called()

    def test_default_probe_blocks_only_export_and_next_batch_rechecks(self):
        blocked = {'result': 'blocked', 'stage': 'container', 'summary': 'Docker inspect timeout'}
        self.probe.side_effect = [blocked, {'result': 'passed'}]
        with patch.object(preflight, 'check_api', return_value={}), \
                patch.object(preflight, 'require_browser_tools'), \
                patch.object(preflight, 'check_export', return_value={}) as export, \
                patch.object(preflight, 'run_acceptance', return_value={}) as migration:
            first = preflight.run_cases(self.root, self.root, self.root, self.root)
            self.assertEqual([item['result'] for item in first.values()], ['passed', 'blocked', 'passed'])
            self.assertIn('Docker inspect timeout', first['T12']['reason'])
            self.assertEqual(json.loads((self.root / 'docker-preflight.json').read_text(encoding='utf-8')), blocked)
            export.assert_not_called()
            (self.root / 'retry').mkdir()
            second = preflight.run_cases(self.root / 'retry', self.root, self.root, self.root)
        self.assertTrue(all(item['result'] == 'passed' for item in second.values()))
        export.assert_called_once()
        self.assertEqual(migration.call_count, 2)

    def test_export_failure_does_not_prevent_separate_migration(self):
        with patch.object(preflight, 'check_api', return_value={}), \
                patch.object(preflight, 'require_browser_tools'), \
                patch.object(preflight, 'check_export', side_effect=AssertionError('detail mismatch')), \
                patch.object(preflight, 'run_acceptance', return_value={'result': 'passed'}) as migration:
            cases = preflight.run_cases(self.root, self.root, self.root, self.root)
        self.assertEqual(cases['T12']['result'], 'failed')
        self.assertEqual(cases['T15']['result'], 'passed')
        migration.assert_called_once()

    def test_build_must_pass_before_workbench_download(self):
        for result, error in [('failed', AssertionError), ('blocked', preflight.Blocked)]:
            with self.subTest(result=result), patch.object(preflight, 'browser_check') as browser:
                server = preflight.create_server(self.root / f'{result}.sqlite3', build_cache=self.root)
                self.addCleanup(server.server_close)
                self.enterContext(patch.object(server.runtime, 'check_build'))
                self.enterContext(patch.object(server, 'serve_forever'))
                server.runtime.check_build.return_value = {'result': result, 'stage': 'build', 'summary': result}
                with self.assertRaises(error):
                    preflight.download_export(server, self.root, self.root, self.root)
                browser.assert_not_called()
                server.serve_forever.assert_not_called()

    def test_unzip_accepts_fixed_b_rendered_from_persisted_spec(self):
        expected = document_files(json.loads(_json(document_spec('split'))))
        archive = self.root / 'download.zip'
        with ZipFile(archive, 'w') as bundle:
            for name, content in expected.items():
                bundle.writestr(name, content)
        destination = self.root / 'standalone'
        preflight.unpack_export(archive, destination)
        self.assertEqual((destination / 'src/App.vue').read_bytes(), expected['src/App.vue'].encode())

    def test_unzip_rejects_changed_or_extra_files_before_writing(self):
        expected = document_files(json.loads(_json(document_spec('split'))))
        for changes in ({'package.json': '{}'}, {'extra.txt': 'extra'}):
            with self.subTest(changes=changes):
                archive = self.root / 'download.zip'
                with ZipFile(archive, 'w') as bundle:
                    for name, content in {**expected, **changes}.items():
                        bundle.writestr(name, content)
                with self.assertRaisesRegex(AssertionError, 'ZIP'):
                    preflight.unpack_export(archive, self.root / 'unpacked')
                self.assertFalse((self.root / 'unpacked').exists())
