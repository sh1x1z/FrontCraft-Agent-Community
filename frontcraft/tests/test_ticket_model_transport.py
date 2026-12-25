import json
import os
import unittest
from unittest.mock import Mock, patch

from engine.live_policy import MODEL
from engine.natural_language_spec import ticket_observation
from engine.responses_adapter import build_request
from engine.ticket_model import deepseek_ticket_transport
from engine.trusted_ticket import ticket_spec


def request_payload():
    requirement = "把工单标题改为值班队列"
    return build_request(MODEL, "ticket_page_spec", requirement,
                         ticket_observation(ticket_spec(), requirement))


class TicketModelTransportTests(unittest.TestCase):
    def test_missing_key_blocks_before_transport(self):
        with patch.dict(os.environ, {}, clear=True), patch("engine.ticket_model.send_once") as send:
            with self.assertRaisesRegex(ValueError, "未配置 DEEPSEEK_API_KEY"):
                deepseek_ticket_transport(request_payload())

        send.assert_not_called()

    def test_configured_key_is_passed_only_to_transport(self):
        payload = request_payload()
        reply = {"status": "completed", "usage": {"input_tokens": 2, "output_tokens": 1}, "output": []}

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture-secret"}, clear=True), \
                patch("engine.ticket_model.send_once", return_value=reply) as send:
            result = deepseek_ticket_transport(payload)

        self.assertIs(result, reply)
        send.assert_called_once_with("fixture-secret", payload)
        self.assertNotIn("fixture-secret", str(send.call_args.args[1]))

    def test_unapproved_input_field_is_rejected_before_transport(self):
        payload = request_payload()
        input_value = json.loads(payload["input"])
        input_value["pendingField"] = "reasonLabel"
        payload["input"] = json.dumps(input_value, ensure_ascii=False)

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture-secret"}, clear=True), \
                patch("engine.ticket_model.send_once") as send:
            with self.assertRaisesRegex(ValueError, "不符合固定工单请求"):
                deepseek_ticket_transport(payload)

        send.assert_not_called()

    def test_oversized_instruction_is_rejected_before_transport(self):
        payload = request_payload()
        input_value = json.loads(payload["input"])
        input_value["instruction"] = "x" * 2001
        payload["input"] = json.dumps(input_value, ensure_ascii=False)

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture-secret"}, clear=True), \
                patch("engine.ticket_model.send_once") as send:
            with self.assertRaisesRegex(ValueError, "不符合固定工单请求"):
                deepseek_ticket_transport(payload)

        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
