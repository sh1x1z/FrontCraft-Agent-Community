import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from evals import offline_cli as cli


class OfflineCliTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(cli, 'OUTPUT', self.root))
        self.enterContext(patch.object(cli, 'environment', return_value={
            'modelCalls': 0, 'head': 'abc123', 'dirty': True, 'started': '2026-12-19'}))
        self.enterContext(patch('builtins.print'))
        self.args = ['--npm-cache', 'missing', '--playwright-path', 'missing', '--chrome', 'missing']

    def test_isolates_retries_and_fails_on_block_or_failure(self):
        with patch.object(cli, 'execute', return_value={}) as execute:
            self.assertEqual(cli.main(self.args + ['--case', 'ambiguous-status']), 0)
            execute.side_effect = AssertionError('not as expected')
            self.assertEqual(cli.main(self.args + ['--case', 'ambiguous-status']), 1)
            self.assertEqual(cli.main(self.args), 1)
        batches = list(self.root.iterdir())
        self.assertEqual(len(batches), 3)
        for batch in batches:
            self.assertTrue((batch / 'summary.json').is_file())
            self.assertTrue((batch / 'report.md').is_file())
            env = json.loads((batch / 'environment.json').read_text(encoding='utf-8'))
            self.assertEqual(env['modelCalls'], 0)
            self.assertGreaterEqual(env['seconds'], 0)

    def test_unknown_case_rejected_before_running(self):
        with patch('sys.stderr'), self.assertRaises(SystemExit):
            cli.main(self.args + ['--case', 'live'])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_extended_report_is_marked_separately_and_rejects_single_case_selection(self):
        with patch.object(cli, 'execute', return_value={}) as execute:
            self.assertEqual(cli.main(self.args + ['--suite', 'extended']), 0)
            with patch('sys.stderr'), self.assertRaises(SystemExit):
                cli.main(self.args + ['--suite', 'extended', '--case', 'ambiguous-status'])
            self.assertEqual(execute.call_count, 36)
        batch, = self.root.iterdir()
        env = json.loads((batch / 'environment.json').read_text(encoding='utf-8'))
        self.assertEqual(env['suite'], 'extended')
        text = (batch / 'report.md').read_text(encoding='utf-8')
        self.assertIn('扩展套件', text)
        self.assertIn('不是保留集', text)
        self.assertIn('36/36 (100.0%)', text)
        self.assertIn('N/A', text)
        self.assertNotIn('fault_injection / C', text)
