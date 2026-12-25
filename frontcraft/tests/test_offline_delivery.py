import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from runner import offline_delivery as delivery, offline_delivery_evidence as evidence


class OfflineDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.output = self.root / 'run'
        self.output.mkdir()
        self.tools = (self.root / 'cache', self.root / 'playwright', self.root / 'chrome')
        self.identity = {'head': 'a' * 40, 'dirty': False}

    def run_selected(self, selection, statuses):
        def checks(group, *_args):
            return {'result': statuses[group], 'exitCode': 0 if statuses[group] == 'passed' else 1}
        with patch.object(delivery, 'run_group', side_effect=checks) as run, \
                patch.object(delivery, 'git_identity', return_value=self.identity), \
                contextlib.redirect_stdout(io.StringIO()):
            report = delivery.run_delivery(self.output, self.tools, selection)
        return report, [call.args[0] for call in run.call_args_list]

    def test_partial_run_keeps_all_unselected_groups_unexecuted(self):
        report, ran = self.run_selected({'ticket', 'python'}, {'ticket': 'passed', 'python': 'passed'})
        self.assertEqual(ran, ['python', 'ticket'])
        self.assertEqual(tuple(report['groups']), delivery.GROUPS)
        self.assertEqual(report['groups']['workbench']['result'], 'not_run')
        self.assertEqual((report['result'], report['exitCode']), ('partial', 3))
        self.assertEqual(json.loads((self.output / 'index.json').read_text(encoding='utf-8')), report)

    def test_failure_does_not_skip_other_groups_and_overrides_blocked(self):
        statuses = dict.fromkeys(delivery.GROUPS, 'passed')
        statuses.update(workbench='failed', public='blocked')
        report, ran = self.run_selected(set(delivery.GROUPS), statuses)
        self.assertEqual(tuple(ran), delivery.GROUPS)
        self.assertEqual((report['result'], report['exitCode']), ('failed', 1))
        self.assertEqual(report['groups']['public']['result'], 'blocked')
        self.assertEqual(report['groups']['ticket']['result'], 'passed')

    def test_blocked_and_complete_have_distinct_statuses(self):
        report, _ = self.run_selected({'workbench'}, {'workbench': 'blocked'})
        self.assertEqual((report['result'], report['exitCode']), ('blocked', 2))
        report, _ = self.run_selected(set(delivery.GROUPS), dict.fromkeys(delivery.GROUPS, 'passed'))
        self.assertEqual((report['result'], report['exitCode']), ('passed', 0))


class EvidenceIndexTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.run = self.root / 'artifacts/local-delivery/run'
        self.run.mkdir(parents=True)
        self.public = self.root / 'artifacts/release-preflight/batch'
        self.public.mkdir(parents=True)
        self.identity = {'head': 'a' * 40, 'dirty': False}
        self.write(self.public / 'environment.json', {**self.identity, 'modelCalls': 0, 'excludedCases': ['T14']})
        self.cases = {f'T{i:02}': {'result': 'passed'} for i in [*range(1, 14), 15]}
        self.write(self.public / 'results.json', self.cases)

    def write(self, path, value):
        path.write_text(json.dumps(value), encoding='utf-8')

    def index(self, folder=None, *, prior=(), code=0):
        log = f'Evidence: {folder or self.public}\n'
        return evidence.index_batch('public', log, self.root, self.run, set(prior), self.identity, code)

    def test_selects_current_batch_and_only_relative_paths(self):
        result = self.index()
        self.assertEqual(result['evidence'], 'artifacts/release-preflight/batch')
        self.assertEqual(result['batch'], 'batch')
        self.assertEqual(set(result['reports']), {f'{result["evidence"]}/{name}'
                                               for name in ('environment.json', 'results.json')})

    def test_rejects_reused_wrong_and_ambiguous_batch(self):
        wrong = self.root / 'artifacts/evaluations/batch'
        wrong.mkdir(parents=True)
        for folder, prior in ((self.public, {self.public}), (wrong, set()), (self.public.parent, set())):
            with self.subTest(folder=folder, prior=prior), self.assertRaises(ValueError):
                self.index(folder, prior=prior)
        with self.assertRaises(ValueError):
            evidence.index_batch('public', f'Evidence: {self.public}\nEvidence: {wrong}', self.root, self.run,
                                 set(), self.identity, 0)

    def test_wrong_commit_missing_files_and_incomplete_pass_are_not_green(self):
        with self.assertRaises(ValueError):
            self.index(code=1)
        self.write(self.public / 'environment.json', {**self.identity, 'head': 'b' * 40,
                                                     'modelCalls': 0, 'excludedCases': ['T14']})
        with self.assertRaises(ValueError):
            self.index()
        (self.public / 'environment.json').unlink()
        with self.assertRaises(OSError):
            self.index()
        self.write(self.public / 'environment.json', {**self.identity, 'modelCalls': 0, 'excludedCases': ['T14']})
        self.cases.pop('T15')
        self.write(self.public / 'results.json', self.cases)
        with self.assertRaises(ValueError):
            self.index()

    def test_malformed_report_is_rejected(self):
        self.write(self.public / 'environment.json', [])
        with self.assertRaisesRegex(ValueError, 'Unexpected format'):
            self.index()

    def test_reports_distinguish_blocked_and_unexecuted(self):
        self.cases.update(T03={'result': 'blocked'}, T10={'result': 'not_run'})
        self.write(self.public / 'results.json', self.cases)
        result = self.index(code=1)
        self.assertEqual(result['result'], 'blocked')
        self.assertEqual(result['counts'], {'passed': 12, 'blocked': 1, 'not_run': 1})

    def test_checkout_change_cannot_claim_a_pass(self):
        def checks(*_args):
            return {'result': 'passed', 'exitCode': 0}
        with patch.object(delivery, 'run_group', side_effect=checks), \
                patch.object(delivery, 'git_identity', side_effect=[self.identity, {**self.identity, 'dirty': True}]), \
                contextlib.redirect_stdout(io.StringIO()):
            report = delivery.run_delivery(self.run, (self.root,) * 3, set(delivery.GROUPS))
        self.assertEqual((report['result'], report['exitCode']), ('failed', 1))
        self.assertFalse(report['checkoutStable'])
