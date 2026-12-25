import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from engine.contracts import ContractError, parse_openapi_contract

ROOT = Path(__file__).resolve().parents[1]
B = 'documents-b-split'
A = 'documents-a-table'


class ExportTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / 'output'
        self.child_env = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}

    def generate(self, destination, *options):
        return subprocess.run([sys.executable, '-m', 'generator', '--output', str(destination), *options],
                              cwd=ROOT, capture_output=True, text=True, encoding='utf-8', env=self.child_env)

    def test_default_b_and_exact_archive(self):
        result = self.generate(self.output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.output / A).exists())
        with ZipFile(self.output / f'{B}.zip') as archive:
            self.assertCountEqual(archive.namelist(), ['package.json', 'package-lock.json', 'README.md',
                'index.html', 'tsconfig.json', 'vite.config.ts', 'documents.json',
                'src/App.vue', 'src/main.ts', 'src/env.d.ts'])
            for name in archive.namelist():
                self.assertEqual(archive.read(name), (self.output / B / name).read_bytes())
            self.assertIn(b'npm ci', archive.read('README.md'))
            package = json.loads(archive.read('package.json'))
            lock = json.loads(archive.read('package-lock.json'))['packages']['']
            for key in ('dependencies', 'devDependencies'):
                self.assertEqual(package[key], lock[key])
            docs = json.loads(archive.read('documents.json'))
            self.assertEqual(len({doc['id'] for doc in docs}), 23)
            failed = [doc for doc in docs if doc['status'] == 'FAILED']
            self.assertEqual(len(failed), 12)
            self.assertEqual(failed[0]['id'], 'doc-017')
            self.assertTrue(any(doc['errorMessage'] is None for doc in failed))
            self.assertEqual(docs, sorted(docs, key=lambda doc: doc['updatedAt'], reverse=True))

    def test_both_reproducible(self):
        second = self.output.with_name('second')
        for output in (self.output, second):
            result = self.generate(output, '--layout', 'both')
            self.assertEqual(result.returncode, 0, result.stderr)
        for name, layout in [(B, 'split'), (A, 'table-drawer')]:
            self.assertEqual((self.output / f'{name}.zip').read_bytes(), (second / f'{name}.zip').read_bytes())
            self.assertIn('layout-' + layout, (second / name / 'src/App.vue').read_text(encoding='utf-8'))

    def test_invalid_option_and_occupied_output_leave_no_writes(self):
        self.assertEqual(self.generate(self.output, '--layout', 'grid').returncode, 2)
        self.assertFalse(self.output.exists())
        self.output.mkdir()
        sentinel = self.output / f'{A}.zip'
        sentinel.write_bytes(b'original')
        self.assertEqual(self.generate(self.output, '--layout', 'both').returncode, 2)
        self.assertEqual(sentinel.read_bytes(), b'original')
        self.assertEqual(list(self.output.iterdir()), [sentinel])

    def test_invalid_response_refs_report_contract_location(self):
        for target in ('Missing', 'Document'):
            with self.subTest(target=target):
                document = json.loads((ROOT / 'examples/documents/documents.openapi.json').read_bytes())
                document['components']['schemas']['Document']['properties']['parent'] = {'$ref': '#/components/schemas/' + target}
                with self.assertRaises(ContractError) as raised:
                    parse_openapi_contract(document)
                self.assertTrue(raised.exception.path.endswith('/$ref'))
