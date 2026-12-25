"""No real credentials or network calls in these T14 tests."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from evals import deepseek_trial as trial


def result(name, args, *, tokens=100):
    reply = {"status": "completed", "model": "deepseek-flash",
             "usage": {"input_tokens": tokens, "output_tokens": 12},
             "output": [{"type": "function_call", "name": name, "arguments": json.dumps(args)}]}
    return Mock(status=200, read=Mock(return_value=json.dumps(reply).encode()))


class DeepSeekTrialTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.audit = Path(directory.name) / "trial.jsonl"
        self.https = self.enterContext(patch.object(trial, "HTTPSConnection"))
        self.connection = self.https.return_value
        self.enterContext(patch.object(trial, "load_deepseek_api_key", return_value="test-only-credential"))

    def events(self):
        text = self.audit.read_text(encoding="utf-8")
        for secret in ("test-only-credential", "逐条核对", "Authorization", "sensitive"):
            self.assertNotIn(secret, text)
        return [json.loads(line) for line in text.splitlines()]

    def test_only_reviewed_payloads_reach_deepseek_and_repeat_is_blocked(self):
        self.connection.getresponse.side_effect = [result("recommend_layout", {"choice": "B"}),
                                                   result("highlight_failure", {})]
        trial.run_trial(self.audit)
        with self.assertRaises(FileExistsError):
            trial.run_trial(self.audit)
        self.assertEqual(self.connection.request.call_count, 2)
        for call in self.https.call_args_list:
            self.assertEqual(call.args[0], "api.deepseek.com")
        requests = self.connection.request.call_args_list
        for call, expected in zip(requests, trial.trial_requests("deepseek-flash")):
            self.assertEqual(call.args, ("POST", "/responses"))
            self.assertEqual(json.loads(call.kwargs["body"]), expected)
            self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer test-only-credential")
        events = self.events()
        self.assertEqual([e["status"] for e in events], ["pending", "accepted", "pending", "accepted", "passed"])
        self.assertEqual(events[1]["recommendation"], "B")
        self.assertEqual(events[-1]["peakMicroCny"], 592)
        self.assertEqual(events[-1]["layout"], "split")
        self.assertTrue(events[-1]["emphasizeFailure"])

    def test_timeout_or_bad_response_cannot_spend_the_second_request(self):
        for attempt, response in enumerate([TimeoutError("sensitive"), Mock(status=307), Mock(status=401),
                                             Mock(status=200, read=Mock(return_value=b'sensitive')),
                                             result("unsupported", {}), result("recommend_layout", {"choice":"B"}, tokens=9000)]):
            with self.subTest(attempt=attempt):
                self.audit = self.audit.with_name(f"{attempt}.jsonl")
                self.connection.getresponse.side_effect = [response]
                with self.assertRaises((ValueError, RuntimeError)) as error:
                    trial.run_trial(self.audit)
                self.assertNotIn("sensitive", str(error.exception))
                self.assertEqual(self.connection.request.call_count, attempt+1)
                self.assertEqual(self.events()[-1]["status"], "stopped")

    def test_budget_and_unreviewed_payload_are_blocked_before_network(self):
        with patch.object(trial, "BUDGET_MICRO_CNY", 36000), self.assertRaises(ValueError):
            trial.run_trial(self.audit)
        with patch.object(trial, "APPROVED_HASHES", ("wrong", "wrong")), self.assertRaises(ValueError):
            trial.run_trial(self.audit)
        self.https.assert_not_called()
        self.assertFalse(self.audit.exists())

    def test_cli_needs_explicit_run_flag(self):
        with (patch("sys.argv", ["evals.deepseek_trial"]), patch("sys.stderr", io.StringIO()),
              patch.object(trial, "run_trial") as run):
            with self.assertRaises(SystemExit) as error:
                trial.main()
            self.assertEqual(error.exception.code, 2)
            run.assert_not_called()
