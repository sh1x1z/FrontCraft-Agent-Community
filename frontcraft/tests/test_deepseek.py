"""Bounded DeepSeek transport tests; no credentials or network calls."""

import unittest
from unittest.mock import Mock

from engine.deepseek import MAX_REQUEST_BYTES, request_body, send_once


class DeepSeekTransportTests(unittest.TestCase):
    def test_oversized_request_is_rejected_before_opening_connection(self):
        connection_factory = Mock()

        with self.assertRaisesRegex(ValueError, "请求体超过本地限制"):
            send_once("fixture-secret", {"input": "x" * (64 * 1024)}, connection_factory)

        connection_factory.assert_not_called()

    def test_request_at_local_byte_limit_is_sent_once(self):
        response_body = b'{"status":"completed","usage":{"input_tokens":0,"output_tokens":0},"output":[]}'
        response = Mock(status=200, read=Mock(return_value=response_body))
        connection = Mock()
        connection.getresponse.return_value = response
        connection_factory = Mock(return_value=connection)
        base_payload = {"input": ""}
        padding = MAX_REQUEST_BYTES - len(request_body(base_payload))
        payload = {"input": "x" * padding}

        reply = send_once("fixture-secret", payload, connection_factory)

        self.assertEqual(len(connection.request.call_args.kwargs["body"]), MAX_REQUEST_BYTES)
        self.assertEqual(connection.request.call_count, 1)
        self.assertEqual(reply["status"], "completed")

    def test_request_uses_fixed_endpoint_and_keeps_key_out_of_body(self):
        response = Mock(status=200, read=Mock(return_value=b'{"status":"completed"}'))
        connection = Mock()
        connection.getresponse.return_value = response
        connection_factory = Mock(return_value=connection)

        send_once("fixture-secret", {"model": "offline-model", "input": "synthetic"}, connection_factory)

        connection_factory.assert_called_once_with("api.deepseek.com", timeout=30)
        args, kwargs = connection.request.call_args
        self.assertEqual(args[:2], ("POST", "/responses"))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fixture-secret")
        self.assertNotIn(b"fixture-secret", kwargs["body"])
        self.assertEqual(connection.request.call_count, 1)
        connection.close.assert_called_once_with()

    def test_http_failure_is_not_retried_and_connection_is_closed(self):
        response = Mock(status=429, read=Mock())
        connection = Mock()
        connection.getresponse.return_value = response
        connection_factory = Mock(return_value=connection)

        with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
            send_once("fixture-secret", {"input": "synthetic"}, connection_factory)

        self.assertEqual(connection.request.call_count, 1)
        response.read.assert_not_called()
        connection.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
