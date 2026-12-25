import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evals import review_batch as batch, review_runtime as runtime


EXPECTED = (
    ('observation_review', 'observation-status'),
    ('exhibit_review', 'exhibit-pagination'),
    ('specimen_review', 'specimen-detail'),
    ('note_review', '04'),
    ('seed_lot_review', 'seed-lot-migration'),
    ('revision_zip_review', 'revision-zip'),
)


class ReviewBatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(batch, 'OUTPUT', self.root / 'batch output'))
        self.enterContext(patch('builtins.print'))
        self.tools = ('--npm-cache', str(self.root / 'npm cache'), '--playwright-path',
                      str(self.root / 'playwright'), '--chrome', str(self.root / 'chrome.exe'))

    def run_batch(self, outcomes):
        def normalized_path(value):
            return os.path.normcase(os.path.realpath(value))

        def run_logged(command, cwd, environment, output, name, timeout):
            offset = len(modules)
            module, case_id = EXPECTED[offset]
            modules.append(command[2])
            self.assertEqual(command[1:3], ['-m', f'evals.{module}'])
            self.assertEqual(command[3:9:2], list(self.tools[::2]))
            self.assertEqual(
                [normalized_path(path) for path in command[4:9:2]],
                [normalized_path(path) for path in self.tools[1::2]],
            )
            self.assertEqual(cwd, runtime.ROOT)
            self.assertNotIn('DEEPSEEK_API_KEY', environment)
            self.assertEqual(environment['PYTHONUTF8'], '1')
            self.assertEqual(environment['npm_config_offline'], 'true')
            evidence = Path(command[command.index('--output-dir') + 1])
            self.assertEqual(evidence.parent, output)
            (output / f'{name}.stderr.txt').write_text('case log', encoding='utf-8')
            outcome = outcomes[offset]
            if outcome == 'launch-error':
                raise OSError('could not start Python')
            evidence.mkdir()
            if outcome == 'missing':
                (evidence / 'partial.txt').touch()
                return 1
            (evidence / 'report.md').touch()
            if outcome == 'bad-json':
                (evidence / 'report.json').write_text('{', encoding='utf-8')
                return 1
            result = 'passed' if outcome in ('wrong-case', 'wrong-exit') else outcome
            report = {'source': 'synthetic-review-drill', 'caseId': case_id,
                      'result': result, 'modelCalls': 0}
            if outcome == 'wrong-case':
                report['caseId'] = 'some-other-case'
            runtime.write_json(evidence / 'report.json', report)
            return int(result != 'passed' or outcome == 'wrong-exit')

        modules = []
        with patch.object(runtime, 'run_logged', side_effect=run_logged), \
                patch.dict('os.environ', DEEPSEEK_API_KEY='test-key'):
            exit_code = batch.main(self.tools)
        self.assertEqual(modules, [f'evals.{module}' for module, _ in EXPECTED])
        output, = batch.OUTPUT.iterdir()
        summary = json.loads((output / 'summary.json').read_text(encoding='utf-8'))
        return exit_code, output, summary

    def test_all_pass_with_relative_links_and_separate_counts(self):
        code, output, summary = self.run_batch(['passed'] * 6)
        self.assertEqual(code, 0)
        self.assertEqual(summary['result'], 'passed')
        self.assertEqual(summary['modelCalls'], 0)
        self.assertEqual(summary['counts'], dict(passed=6, failed=0, blocked=0, error=0))
        self.assertEqual([item['caseId'] for item in summary['cases']], [case_id for _, case_id in EXPECTED])
        markdown = (output / 'report.md').read_text(encoding='utf-8')
        for item in summary['cases']:
            self.assertEqual(item['exitCode'], 0)
            self.assertTrue((output / item['report']).is_file())
            self.assertIn(f"]({item['report']})", markdown)
        self.assertNotIn(str(output), markdown)

    def test_preserves_failure_block_and_partial_evidence_and_runs_later_cases(self):
        code, output, summary = self.run_batch(['failed', 'blocked', 'missing', 'launch-error', 'bad-json', 'passed'])
        self.assertEqual(code, 1)
        self.assertEqual(summary['result'], 'failed')
        self.assertEqual(summary['counts'], dict(passed=1, failed=1, blocked=1, error=3))
        failed, blocked, missing, launch_error, bad_json, last = summary['cases']
        self.assertEqual([item['result'] for item in (failed, blocked, missing, launch_error, bad_json, last)],
                         ['failed', 'blocked', 'error', 'error', 'error', 'passed'])
        self.assertEqual(missing['exitCode'], 1)
        self.assertIsNone(launch_error['exitCode'])
        self.assertIn('could not start Python', launch_error['error'])
        self.assertTrue((output / missing['evidenceDir'] / 'partial.txt').is_file())
        self.assertTrue((output / missing['stderr']).is_file())
        self.assertTrue((output / last['report']).is_file())

    def test_exit_code_or_case_identity_mismatch_cannot_pass(self):
        code, output, summary = self.run_batch(['wrong-exit', 'wrong-case', *(['passed'] * 4)])
        self.assertEqual(code, 1)
        self.assertEqual(summary['counts']['error'], 2)
        for item in summary['cases'][:2]:
            self.assertEqual(item['result'], 'error')
            self.assertTrue((output / item['report']).is_file())

    def test_block_only_is_not_passed(self):
        code, _, summary = self.run_batch(['blocked'] * 6)
        self.assertEqual(code, 1)
        self.assertEqual(summary['result'], 'blocked')
        self.assertEqual(summary['counts'], dict(passed=0, failed=0, blocked=6, error=0))

    def test_explicit_case_evidence_directory_must_not_exist(self):
        directory = self.root / 'case output'
        self.assertEqual(runtime.review_output('existing', directory), directory)
        marker = directory / 'saved.txt'
        marker.touch()
        with self.assertRaises(FileExistsError):
            runtime.review_output('existing', directory)
        self.assertTrue(marker.is_file())
