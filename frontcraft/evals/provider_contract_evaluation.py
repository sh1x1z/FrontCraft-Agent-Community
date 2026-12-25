"""Evaluate both fixed provider contracts without credentials or network access."""

from __future__ import annotations

import hashlib
import json
from unittest.mock import Mock

from engine.natural_language_spec import ticket_observation
from engine.provider_config import load_provider_config
from engine.provider_transport import send_once
from engine.responses_adapter import build_request
from engine.trusted_ticket import ticket_spec


INSTRUCTION = "把标题改为「晨班工单」"
FAKE_KEY = "fixture-only-key"
EXPECTED_ROUTES = {
    "deepseek": ("api.deepseek.com", "/responses"),
    "bailian": ("ws-fixture.cn-beijing.maas.aliyuncs.com", "/compatible-mode/v1/chat/completions"),
}
EXPECTED_TOOL_ARGS = json.dumps({
    "decision": "generate",
    "question": None,
    "page": {"title": "晨班工单", "description": None, "reasonLabel": None},
}, ensure_ascii=False, separators=(",", ":"))


class _FixtureResponse:
    def __init__(self, body: dict):
        self.status = 200
        self._body = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def read(self, _limit):
        return self._body


def _responses_reply():
    return {
        "status": "completed",
        "usage": {"input_tokens": 31, "output_tokens": 7},
        "output": [{"type": "function_call", "name": "decide_ticket_page_spec",
                    "arguments": EXPECTED_TOOL_ARGS}],
    }


def _chat_reply():
    return {
        "choices": [{"message": {"tool_calls": [{
            "type": "function", "function": {
                "name": "decide_ticket_page_spec", "arguments": EXPECTED_TOOL_ARGS,
            },
        }]}}],
        "usage": {"prompt_tokens": 31, "completion_tokens": 7},
    }


def _run(provider: str):
    values = {"FRONTCRAFT_PROVIDER": provider}
    if provider == "bailian":
        values.update({"DASHSCOPE_WORKSPACE_ID": "ws-fixture", "DASHSCOPE_MODEL": "qwen-plus"})
    config = load_provider_config(values)
    payload = build_request(config.model, "ticket_page_spec", INSTRUCTION,
                            ticket_observation(ticket_spec(), INSTRUCTION))
    connection = Mock()
    connection.getresponse.return_value = _FixtureResponse(
        _responses_reply() if provider == "deepseek" else _chat_reply()
    )
    factory = Mock(return_value=connection)
    reply = send_once(FAKE_KEY, payload, config, factory)
    method, path = connection.request.call_args.args
    host = factory.call_args.args[0]
    body = connection.request.call_args.kwargs["body"]
    wire = json.loads(body)
    expected_keys = ({"model", "store", "max_output_tokens", "instructions", "input", "tools",
                      "tool_choice", "parallel_tool_calls", "reasoning"}
                     if provider == "deepseek" else
                     {"model", "messages", "tools", "tool_choice", "parallel_tool_calls", "max_tokens",
                      "enable_thinking"})
    controls_exact = (wire.get("parallel_tool_calls") is False and
                      (wire.get("tool_choice") == "required" if provider == "deepseek" else
                       wire.get("tool_choice") == "auto" and wire.get("enable_thinking") is False))
    return {
        "provider": provider,
        "protocol": config.protocol,
        "endpoint": f"{config.base_url}{config.request_path}",
        "wireKeys": sorted(wire),
        "wireShapeExact": set(wire) == expected_keys and controls_exact,
        "requestSha256": hashlib.sha256(body).hexdigest(),
        "keyAbsentFromBody": FAKE_KEY.encode("utf-8") not in body,
        "host": host,
        "path": path,
        "routeExact": (factory.call_count == connection.request.call_count == 1
                       and method == "POST" and (host, path) == EXPECTED_ROUTES[provider]),
        "normalizedReplyExact": reply == _responses_reply(),
    }


def evaluate():
    records = [_run(provider) for provider in ("deepseek", "bailian")]
    return {
        "suite": "ticket-provider-contract-v1",
        "realModel": {"executed": False, "calls": 0},
        "records": records,
        "passed": all(record["wireShapeExact"] and record["keyAbsentFromBody"]
                      and record["routeExact"] and record["normalizedReplyExact"] for record in records),
    }


def main():
    report = evaluate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
