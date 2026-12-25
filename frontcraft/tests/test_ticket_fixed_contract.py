"""Exercise the fixed trial through the real decoder with an offline sender."""

import unittest
from unittest.mock import Mock

from engine.live_policy import MODEL
from engine.natural_language_spec import ticket_proposal_for_spec
from engine.responses_adapter import ResponsesAdapter
from engine.ticket_model import ticket_model_response
from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_review import INSTRUCTION, fixed_request


class FixedContractTests(unittest.TestCase):
    def test_single_function_after_reasoning_or_explicit_refusal(self):
        payload = fixed_request()
        for expected in ("ready", "rejected"):
            reply = ticket_model_response(payload)
            if expected == "rejected":
                reply["output"] = [{"type": "function_call", "name": "unsupported", "arguments": "{}"}]
            reply["output"].insert(0, {"type": "reasoning", "summary": []})
            sender = Mock(return_value=reply)
            adapter = ResponsesAdapter(MODEL, sender)
            result = ticket_proposal_for_spec(INSTRUCTION, ticket_spec(), adapter)
            sender.assert_called_once_with(payload)
            self.assertEqual(result.status, expected)
            if expected == "ready":
                target = ticket_spec()
                target["page"]["title"] = "晨班工单"
                self.assertEqual(result.spec, target)
            else:
                self.assertIsNone(result.spec)

    def test_failed_contract_preserves_only_known_usage_without_retry(self):
        payload = fixed_request()
        double = ticket_model_response(payload)
        double["output"] *= 2
        missing = ticket_model_response(payload)
        del missing["usage"]
        for failure, exception, counts in (
            (double, ValueError, (31, 7)), (missing, ValueError, (None, None)),
            (TimeoutError("private"), RuntimeError, (None, None)),
        ):
            sender = Mock(side_effect=[failure])
            adapter = ResponsesAdapter(MODEL, sender)
            with self.assertRaises(exception) as caught:
                ticket_proposal_for_spec(INSTRUCTION, ticket_spec(), adapter)
            sender.assert_called_once_with(payload)
            self.assertEqual(len(adapter.records), 1)
            record = adapter.records[0]
            self.assertEqual((record["inputTokens"], record["outputTokens"]), counts)
            self.assertNotIn("private", str(caught.exception))
            self.assertNotIn("晨班工单", str(record))
