import json
import unittest

from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_manifest import digest
from evals.ticket_trial_receipt import score_claim
from evals.ticket_trial_receipt import parse_receipt
from evals.ticket_trial_report import compare
from evals.ticket_trial_review import approval_summary


def sample(**changes):
    summary = approval_summary()
    binding = {key: summary[key] for key in ("recipient", "model", "requestSha256")}
    return json.dumps({
        **binding, "source": "operator-reported", "calls": 1, "status": "rejected",
        "usage": {"inputTokens": 100, "outputTokens": 10}, "specSha256": None, **changes,
    }).encode()


class ReceiptTests(unittest.TestCase):
    def test_a_self_report_cannot_promote_the_offline_report(self):
        receipt = parse_receipt(sample())
        self.assertEqual(receipt["verification"], "unverified")
        self.assertEqual(receipt["sourceClass"], "operator_reported")
        self.assertEqual(compare()["realModel"], {"status": "not_run", "calls": 0, "metrics": None})

    def test_reject_unbound_or_sensitive_claims_without_echo(self):
        for change in ({"source": "provider-claim"}, {"source": "local-synthetic"},
                       {"source": "simulated"}, {"calls": True},
                       {"calls": 2}, {"recipient": "private"}, {"model": "private"},
                       {"requestSha256": "0" * 64}, {"raw": "private"}, {"verification": "verified"},
                       {"usage": {"inputTokens": True, "outputTokens": 1}},
                       {"usage": {"inputTokens": 10, "outputTokens": 257}},
                       {"status": "ready"}, {"specSha256": "1" * 64}, {"status": "timeout"}):
            with self.assertRaises(ValueError) as error:
                parse_receipt(sample(**change))
            self.assertNotIn("private", str(error.exception))

    def test_invalid_bytes_duplicate_fields_and_oversize_fail_closed(self):
        for raw in (b"\xff", b" " * 4097, b'{"calls":1,' + sample()[1:], b"[]"):
            with self.assertRaises(ValueError):
                parse_receipt(raw)

    def test_only_exact_ready_matches_and_unknown_is_not_a_zero_score(self):
        target = ticket_spec()
        target["page"]["title"] = "晨班工单"
        for changes, expected in (
            ({"status": "ready", "specSha256": digest(target)}, True),
            ({"status": "ready", "specSha256": digest(ticket_spec())}, False),
            ({"status": "rejected"}, False), ({"status": "invalid"}, False),
            ({"status": "timeout", "usage": None}, None),
            ({"status": "usage_unknown", "usage": None}, None),
        ):
            result = score_claim(sample(**changes))
            self.assertIs(result["matchesExpectedSpec"], expected)
            self.assertEqual(result["usageKnown"], expected is not None)
            self.assertEqual(result["reportedAttempts"], 1)
            self.assertFalse(result["eligibleForRealMetrics"])
            self.assertFalse(result["retryAllowed"])
            self.assertNotIn("specSha256", result)

    def test_provider_truth_billing_and_verification_fields_are_rejected(self):
        for change in ({"providerVerified": True}, {"billingCap": 5},
                       {"realModel": {"calls": 1}}, {"signature": "private"},
                       {"usage": {"inputTokens": 8193, "outputTokens": 1}}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError) as error:
                    parse_receipt(sample(**change))
                self.assertNotIn("private", str(error.exception))

    def test_timeout_or_unknown_never_populates_real_trial_metrics(self):
        for status in ("timeout", "usage_unknown"):
            result = score_claim(sample(status=status, usage=None))
            self.assertEqual(result["verification"], "unverified")
            self.assertEqual(result["sourceClass"], "operator_reported")
            self.assertIsNone(result["matchesExpectedSpec"])
            self.assertFalse(result["eligibleForRealMetrics"])
            self.assertFalse(result["retryAllowed"])
            self.assertEqual(compare()["realModel"], {
                "status": "not_run", "calls": 0, "metrics": None,
            })

    def test_failure_timeout_and_unknown_usage_are_terminal_for_one_attempt(self):
        for status, usage in (
            ("rejected", {"inputTokens": 10, "outputTokens": 1}),
            ("invalid", {"inputTokens": 10, "outputTokens": 1}),
            ("timeout", None), ("usage_unknown", None),
        ):
            with self.subTest(status=status):
                result = score_claim(sample(status=status, usage=usage))
                self.assertEqual(result["reportedAttempts"], 1)
                self.assertFalse(result["retryAllowed"])
                self.assertFalse(result["eligibleForRealMetrics"])

    def test_unknown_is_not_accepted_as_zero_usage_or_a_ready_result(self):
        with self.assertRaises(ValueError):
            score_claim(sample(status="usage_unknown", usage={"inputTokens": 0, "outputTokens": 0}))
        with self.assertRaises(ValueError):
            score_claim(sample(status="ready", specSha256="1" * 64, usage=None))
