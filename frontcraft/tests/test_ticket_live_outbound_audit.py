import json
import unittest
from unittest.mock import patch

from engine.provider_transport import provider_request_body
from evals.ticket_live_outbound_audit import evaluate


class TicketLiveOutboundAuditTests(unittest.TestCase):
    def test_both_provider_payloads_stay_within_approved_outbound_scope(self):
        report = evaluate()

        self.assertTrue(report["passed"])
        self.assertEqual(report["realModel"], {"executed": False, "calls": 0})
        self.assertEqual(len(report["records"]), 4)
        self.assertTrue(all(record["passed"] for record in report["records"]))
        self.assertTrue(all(record["checks"]["forbiddenKeysAbsent"] for record in report["records"]))

    def test_bailian_audit_rejects_changed_generation_controls(self):
        def altered_body(payload, config):
            body = json.loads(provider_request_body(payload, config))
            if config.provider == "bailian":
                body["enable_thinking"] = True
            return json.dumps(body).encode()

        with patch("evals.ticket_live_outbound_audit.provider_request_body", altered_body):
            report = evaluate()
        self.assertFalse(report["passed"])
        self.assertEqual([r["provider"] for r in report["records"] if not r["passed"]], ["bailian"] * 2)

    def test_serialized_request_must_match_the_case_not_just_the_outer_keys(self):
        def altered_body(payload, config):
            body = json.loads(provider_request_body(payload, config))
            if config.protocol == "responses":
                content = json.loads(body["input"])
                content["currentDisplay"] = {"listDensity": "standard", "reasonEmphasis": "normal"}
                body["input"] = json.dumps(content)
            else:
                body["messages"].append({"role": "user", "content": "extra fixture"})
            return json.dumps(body).encode()

        with patch("evals.ticket_live_outbound_audit.provider_request_body", altered_body):
            report = evaluate()
        self.assertFalse(report["passed"])
        self.assertEqual({r["provider"] for r in report["records"] if not r["passed"]},
                         {"deepseek", "bailian"})


if __name__ == "__main__":
    unittest.main()
