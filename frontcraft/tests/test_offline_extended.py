import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from evals import offline_extended


class ExtendedChecksTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def test_contract_scenarios_write_distinct_http_assertion_logs(self):
        cases = {
            'missing-status-labels': 'test_contract_import_reports_unresolved_mapping_and_accepts_manual_retry',
            'undocumented-status': 'test_contract_without_status_description_preserves_explicit_labels_in_b',
        }
        for case, name in cases.items():
            with self.subTest(case=case):
                folder = self.folder / case
                folder.mkdir()
                evidence = offline_extended.execute(case, folder)
                self.assertEqual(evidence['tests'], 1)
                self.assertEqual(evidence['check'], name)
                log = (folder / evidence['evidence']).read_text(encoding='utf-8')
                self.assertIn(name, log)
                self.assertNotIn(next(other for other in cases.values() if other != name), log)

    def test_missing_assertion_is_not_a_successful_zero_test_run(self):
        with patch.dict(offline_extended.CHECKS, {'missing-status-labels': ('test_http_api.py', 'test_missing')}):
            with self.assertRaisesRegex(AssertionError, 'Expected exactly one HTTP check'):
                offline_extended.execute('missing-status-labels', self.folder)
            self.assertIn('Ran 0 tests', (self.folder / 'http-tests.txt').read_text(encoding='utf-8'))

    def test_failed_or_skipped_assertions_are_not_passes(self):
        class Failing(unittest.TestCase):
            def test_failure(self):
                self.fail('fixture behavior changed')

            @unittest.skip('fixture unavailable')
            def test_skip(self):
                pass

        for name in ('test_failure', 'test_skip'):
            suite = unittest.TestSuite([Failing(name)])
            with self.subTest(name=name), patch.object(unittest.TestLoader, 'discover', return_value=suite):
                with self.assertRaisesRegex(AssertionError, 'failed or skipped'):
                    offline_extended.execute('missing-status-labels', self.folder)
