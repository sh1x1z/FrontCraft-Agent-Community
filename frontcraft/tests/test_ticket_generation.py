import unittest
from unittest.mock import patch

from engine.natural_language_spec import ticket_observation
from engine.responses_adapter import build_request
from engine.trusted_ticket import ticket_spec
from evals.ticket_generation_fixture import TicketGenerationFixture


class TicketGenerationTests(unittest.TestCase):
    @patch("socket.getaddrinfo", side_effect=AssertionError("offline only"))
    def test_wire_round_trip_uses_a_local_connection_for_both_providers(self, dns):
        for provider in ("deepseek", "bailian"):
            fixture = TicketGenerationFixture(provider)
            prompt = "列表改为紧凑"
            payload = build_request(fixture.config.model, "ticket_page_spec", prompt,
                                    ticket_observation(ticket_spec(), prompt))
            reply = fixture.send(payload)
            self.assertIn("compact", reply["output"][0]["arguments"])
            self.assertEqual(reply["usage"], {"input_tokens": 31, "output_tokens": 7})
            self.assertEqual(len(fixture.requests), 1)
            self.assertNotIn("fixture-only-key", str(fixture.requests))
        dns.assert_not_called()

    def test_generation_report_is_not_real_model_evidence(self):
        from evals.ticket_generation_evaluation import evaluate

        report = evaluate()
        self.assertTrue(report["passed"], report)
        self.assertEqual(report["realModel"], {"status": "not_run", "calls": 0})
        self.assertEqual(len(report["records"]), 10)
        from pathlib import Path
        checklist = (Path(__file__).resolve().parents[1] / "docs/m5-ticket-generation-checklist.md").read_text(
            encoding="utf-8")
        for row in report["records"]:
            if row["case"] == 1:
                self.assertIn(row["bodySha256"], checklist)
        for provider in ("deepseek", "bailian"):
            rows = [row for row in report["records"] if row["provider"] == provider]
            self.assertEqual([row["status"] for row in rows],
                             ["ready", "ready", "ready", "clarification_required", "rejected"])
            self.assertEqual([row["versions"] for row in rows], [1, 2, 3, 3, 3])
