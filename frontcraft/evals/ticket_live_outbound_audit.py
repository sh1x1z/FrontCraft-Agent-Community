"""Audit the bounded ticket-live outbound payload without reading credentials."""

from __future__ import annotations

import json

from engine.natural_language_spec import ticket_observation
from engine.provider_config import load_provider_config
from engine.provider_transport import provider_request_body
from engine.responses_adapter import build_live_ticket_request
from engine.ticket_live_policy import TICKET_LIVE_SCOPE
from engine.trusted_ticket import ticket_spec


CASES = {
    "把标题改为「晨班工单」": None,
    "列表改为紧凑，突出处理记录": {"listDensity": "standard", "reasonEmphasis": "normal"},
}
FORBIDDEN_KEYS = {
    "pendingField", "previousRequirement", "previousTurn", "contract", "response", "code",
    "apiKey", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY",
}
EXPECTED_OPERATIONS = ["listTickets", "getTicket"]
EXPECTED_FIELDS = ["ticketKey", "subject", "state", "changedAt", "resolution"]
EXPECTED_TOOLS = ["decide_ticket_page_spec", "unsupported"]


def _audit_payload(provider: str, requirement: str):
    values = {"FRONTCRAFT_PROVIDER": provider}
    if provider == "bailian":
        values.update({"DASHSCOPE_WORKSPACE_ID": "ws-fixture", "DASHSCOPE_MODEL": "qwen-plus"})
    config = load_provider_config(values)
    payload = build_live_ticket_request(
        config.model, requirement, ticket_observation(ticket_spec(), requirement, include_existing_display=False)
    )
    body = json.loads(provider_request_body(payload, config))
    if config.protocol == "responses":
        observed_input = json.loads(body["input"])
        tools = body["tools"]
        envelope_exact = body == payload
    else:
        observed_input = json.loads(body["messages"][1]["content"])
        tools = [tool["function"] for tool in body["tools"]]
        envelope_exact = body["messages"] == [
            {"role": "system", "content": payload["instructions"]},
            {"role": "user", "content": payload["input"]},
        ]
    expected_input_keys = {"instruction", "operations", "layout", "fields", "currentCopy"}
    if CASES[requirement] is not None:
        expected_input_keys.add("currentDisplay")
    checks = {
        "inputKeysExact": set(observed_input) == expected_input_keys,
        "instructionExact": observed_input.get("instruction") == requirement,
        "envelopeExact": envelope_exact,
        "operationsFixed": observed_input.get("operations") == EXPECTED_OPERATIONS,
        "layoutFixed": observed_input.get("layout") == "split",
        "fieldsFixed": observed_input.get("fields") == EXPECTED_FIELDS,
        "copyKeysExact": set(observed_input.get("currentCopy", {})) == {"title", "description", "reasonLabel"},
        "displayKeysAllowed": observed_input.get("currentDisplay") == CASES[requirement],
        "toolNamesExact": [tool.get("name") for tool in tools] == EXPECTED_TOOLS,
        "scopeFixed": list(TICKET_LIVE_SCOPE) == ["requirement", "current_copy", "current_display", "tool_definitions"],
        "forbiddenKeysAbsent": not any(key in json.dumps(body, ensure_ascii=False) for key in FORBIDDEN_KEYS),
    }
    if config.protocol == "responses":
        checks["wireKeysExact"] = set(body) == {
            "model", "store", "max_output_tokens", "instructions", "input", "tools",
            "tool_choice", "parallel_tool_calls", "reasoning",
        }
    else:
        checks["wireKeysExact"] = set(body) == {
            "model", "messages", "tools", "tool_choice", "parallel_tool_calls", "max_tokens", "enable_thinking",
        }
        checks["controlsExact"] = (
            body.get("model") == config.model and body.get("enable_thinking") is False
            and body.get("tool_choice") == "auto" and body.get("parallel_tool_calls") is False
            and body.get("max_tokens") == 256
        )
    return {"provider": provider, "requirement": requirement, "checks": checks,
            "passed": all(checks.values())}


def evaluate():
    records = [_audit_payload(provider, requirement)
               for provider in ("deepseek", "bailian") for requirement in CASES]
    return {"suite": "ticket-live-outbound-audit-v1",
            "realModel": {"executed": False, "calls": 0}, "records": records,
            "passed": all(record["passed"] for record in records)}


def main():
    report = evaluate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
