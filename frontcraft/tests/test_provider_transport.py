import json
import unittest
from unittest.mock import Mock

from engine.provider_config import load_provider_config
from engine.provider_transport import send_once


class ProviderTransportTests(unittest.TestCase):
    def test_qwen4_max_auto_requires_one_tool_and_never_retries(self):
        config = load_provider_config({
            "FRONTCRAFT_PROVIDER": "bailian", "DASHSCOPE_WORKSPACE_ID": "ws-example",
            "DASHSCOPE_MODEL": "qwen4-max",
        })
        payload = {"model": config.model, "input": "synthetic", "max_output_tokens": 256,
                   "tool_choice": "required", "parallel_tool_calls": False,
                   "tools": [{"type": "function", "name": "decide_ticket_page_spec"},
                             {"type": "function", "name": "unsupported"}]}
        call = {"type": "function", "function": {"name": "unsupported", "arguments": "{}"}}
        for calls in ([call], [], [call, call]):
            with self.subTest(count=len(calls)):
                reply = {"choices": [{"message": {"content": "text", "tool_calls": calls}}],
                         "usage": {"prompt_tokens": 10, "completion_tokens": 2}}
                connection = Mock()
                connection.getresponse.return_value = Mock(status=200, read=Mock(return_value=json.dumps(reply).encode()))
                factory = Mock(return_value=connection)
                if len(calls) == 1:
                    result = send_once("fixture", payload, config, factory)
                    self.assertEqual(result["output"][0]["name"], "unsupported")
                else:
                    with self.assertRaisesRegex(RuntimeError, "唯一工具调用"):
                        send_once("fixture", payload, config, factory)
                connection.request.assert_called_once()
                wire = json.loads(connection.request.call_args.kwargs["body"])
                self.assertEqual(wire["tool_choice"], "auto")
                self.assertIs(wire["enable_thinking"], False)
                self.assertIs(wire["parallel_tool_calls"], False)
                self.assertEqual(wire["max_tokens"], 256)
                self.assertEqual(payload["tool_choice"], "required")

    def test_deepseek_uses_fixed_responses_path_through_provider_transport(self):
        config = load_provider_config({"FRONTCRAFT_PROVIDER": "deepseek"})
        response = Mock(status=200, read=Mock(return_value=b'{"status":"completed"}'))
        connection = Mock()
        connection.getresponse.return_value = response
        factory = Mock(return_value=connection)

        reply = send_once("fixture-secret", {"model": "deepseek-flash", "input": "synthetic",
                                             "max_output_tokens": 256}, config, factory)

        self.assertEqual(reply["status"], "completed")
        factory.assert_called_once_with("api.deepseek.com", timeout=30)
        self.assertEqual(connection.request.call_args.args[:2], ("POST", "/responses"))
        self.assertNotIn(b"fixture-secret", connection.request.call_args.kwargs["body"])

    def test_bailian_converts_responses_payload_to_chat_completion_and_normalizes_tool_call(self):
        config = load_provider_config({
            "FRONTCRAFT_PROVIDER": "bailian",
            "DASHSCOPE_WORKSPACE_ID": "ws-example",
            "DASHSCOPE_MODEL": "qwen-plus",
        })
        response = Mock(status=200, read=Mock(return_value=json.dumps({
            "choices": [{"message": {"tool_calls": [{
                "type": "function",
                "function": {"name": "decide_ticket_page_spec", "arguments": '{"decision":"reject"}'},
            }]}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 4},
        }).encode("utf-8")))
        connection = Mock()
        connection.getresponse.return_value = response
        connection_factory = Mock(return_value=connection)
        payload = {
            "model": "qwen-plus",
            "instructions": "仅输出工具调用",
            "input": '{"instruction":"不支持的操作"}',
            "tools": [{
                "type": "function", "name": "decide_ticket_page_spec",
                "description": "受限提案",
                "strict": True,
                "parameters": {"type": "object", "properties": {}, "required": [],
                               "additionalProperties": False},
            }],
            "tool_choice": "required",
            "parallel_tool_calls": False,
            "max_output_tokens": 256,
            "store": False,
        }

        reply = send_once("fixture-secret", payload, config, connection_factory)

        self.assertEqual(connection_factory.call_args.args[0], "ws-example.cn-beijing.maas.aliyuncs.com")
        self.assertEqual(connection.request.call_args.args[:2], ("POST", "/compatible-mode/v1/chat/completions"))
        wire = json.loads(connection.request.call_args.kwargs["body"])
        self.assertEqual(wire["messages"], [
            {"role": "system", "content": "仅输出工具调用"},
            {"role": "user", "content": '{"instruction":"不支持的操作"}'},
        ])
        self.assertEqual(wire["max_tokens"], 256)
        self.assertEqual(wire["tool_choice"], "auto")
        self.assertIs(wire["enable_thinking"], False)
        self.assertIs(wire["parallel_tool_calls"], False)
        self.assertEqual(wire["tools"][0]["function"]["name"], "decide_ticket_page_spec")
        self.assertEqual(reply["status"], "completed")
        self.assertEqual(reply["usage"], {"input_tokens": 12, "output_tokens": 4})
        self.assertEqual(reply["output"][0]["type"], "function_call")

    def test_bailian_missing_tool_call_or_usage_is_rejected_without_retry(self):
        config = load_provider_config({
            "FRONTCRAFT_PROVIDER": "bailian",
            "DASHSCOPE_WORKSPACE_ID": "ws-example",
            "DASHSCOPE_MODEL": "qwen-plus",
        })
        for response_body in (
            {"choices": [{"message": {"tool_calls": []}},], "usage": {"prompt_tokens": 1, "completion_tokens": 1}},
            {"choices": [{"message": {"tool_calls": [{"function": {"name": "x", "arguments": "{}"}}]}}]},
        ):
            with self.subTest(response_body=response_body):
                response = Mock(status=200, read=Mock(return_value=json.dumps(response_body).encode("utf-8")))
                connection = Mock()
                connection.getresponse.return_value = response
                connection_factory = Mock(return_value=connection)
                with self.assertRaisesRegex(RuntimeError, "结果未知"):
                    send_once("fixture-secret", {"model": "qwen-plus", "input": "x", "tools": [],
                                                 "max_output_tokens": 256}, config,
                              connection_factory)
                self.assertEqual(connection.request.call_count, 1)

    def test_transport_failure_and_oversized_response_are_closed_without_retry(self):
        connection = Mock()
        connection.request.side_effect = OSError("offline")
        factory = Mock(return_value=connection)
        config = load_provider_config({"FRONTCRAFT_PROVIDER": "deepseek"})
        with self.assertRaisesRegex(RuntimeError, "结果未知"):
            send_once("fixture-secret", {"model": "deepseek-flash", "input": "synthetic",
                                          "max_output_tokens": 256}, config, factory)
        self.assertEqual(connection.request.call_count, 1)
        connection.close.assert_called_once_with()

    def test_http_error_and_invalid_usage_are_rejected_after_one_attempt(self):
        config = load_provider_config({"FRONTCRAFT_PROVIDER": "bailian",
                                       "DASHSCOPE_WORKSPACE_ID": "ws-example",
                                       "DASHSCOPE_MODEL": "qwen-plus"})
        payload = {"model": "qwen-plus", "input": "synthetic", "tools": [], "max_output_tokens": 256}
        response = Mock(status=429, read=Mock())
        connection = Mock()
        connection.getresponse.return_value = response
        factory = Mock(return_value=connection)
        with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
            send_once("fixture-secret", payload, config, factory)
        self.assertEqual(connection.request.call_count, 1)
        response.read.assert_not_called()

        body = {"choices": [{"message": {"tool_calls": [{"function": {"name": "x", "arguments": "{}"}}]}}],
                "usage": {"prompt_tokens": True, "completion_tokens": 1}}
        response = Mock(status=200, read=Mock(return_value=json.dumps(body).encode()))
        connection = Mock()
        connection.getresponse.return_value = response
        factory = Mock(return_value=connection)
        with self.assertRaisesRegex(RuntimeError, "结果未知"):
            send_once("fixture-secret", payload, config, factory)
        self.assertEqual(connection.request.call_count, 1)
        connection.close.assert_called_once_with()

        oversized = Mock(status=200, read=Mock(return_value=b"x" * (64 * 1024 + 1)))
        connection = Mock()
        connection.getresponse.return_value = oversized
        factory = Mock(return_value=connection)
        with self.assertRaisesRegex(RuntimeError, "超出读取限制"):
            send_once("fixture-secret", {"model": "qwen-plus", "input": "synthetic",
                                          "max_output_tokens": 256}, config, factory)
        self.assertEqual(connection.request.call_count, 1)
        connection.close.assert_called_once_with()

    def test_preflight_rejects_model_mismatch_and_output_over_limit_before_connection(self):
        config = load_provider_config({"FRONTCRAFT_PROVIDER": "deepseek"})
        factory = Mock()
        for payload in (
            {"model": "other", "input": "synthetic", "max_output_tokens": 256},
            {"model": "deepseek-flash", "input": "synthetic", "max_output_tokens": 257},
        ):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "未发送"):
                send_once("fixture-secret", payload, config, factory)
        factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
