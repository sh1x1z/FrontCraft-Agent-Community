"""Offline-only smoke request plan. No credentials, provider or live database."""

import argparse
import hashlib
import json

from engine.natural_language_spec import ticket_observation
from engine.provider_config import load_provider_config
from engine.provider_transport import provider_request_body
from engine.responses_adapter import build_live_ticket_request
from engine.ticket_live_policy import (
    TicketBudget, TICKET_LIVE_INPUT_LIMIT, TICKET_LIVE_MAX_BUDGET, ticket_preflight_estimate,
)
from engine.trusted_ticket import ticket_spec


def plan(provider, stage, ordinal, estimate, *, model=None):
    if model is not None and (provider != "bailian" or model not in ("qwen-plus", "qwen4-max")):
        raise ValueError("仅百炼预检可选 qwen-plus 或 qwen4-max")
    config = load_provider_config({
        "FRONTCRAFT_PROVIDER": provider, "DASHSCOPE_WORKSPACE_ID": "ws-fixture",
        "DASHSCOPE_MODEL": model or "qwen-plus", "DASHSCOPE_REGION": "cn-beijing",
    })
    instruction = "把标题改为「晨班工单」"
    payload = build_live_ticket_request(
        config.model, instruction, ticket_observation(ticket_spec(), instruction, include_existing_display=False)
    )
    body = provider_request_body(payload, config)
    budget = TicketBudget(stage, ordinal, estimate)
    estimate = ticket_preflight_estimate(config, budget.estimate)
    return {
        "provider": provider, "model": config.model, "protocol": config.protocol,
        "region": config.region, "maxInputTokens": TICKET_LIVE_INPUT_LIMIT,
        "limitMicroCny": TICKET_LIVE_MAX_BUDGET,
        "blockedReason": "estimate_exceeds_limit" if estimate > TICKET_LIVE_MAX_BUDGET else None,
        "instruction": instruction, "bodySha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body), "maxOutputTokens": payload["max_output_tokens"],
        "stage": budget.stage, "ordinal": ordinal, "estimateMicroCny": estimate,
        "cumulativeHoldMicroCny": ordinal * TICKET_LIVE_MAX_BUDGET,
        "calls": 1, "retries": 0, "realCallAllowed": False,
        "unverified": ["target", "price", "cumulativeStop", "ledger", "approval"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("deepseek", "bailian"))
    parser.add_argument("stage", choices=("smoke", "round", "full"))
    parser.add_argument("ordinal", type=int)
    parser.add_argument("estimate", type=int, help="Reviewed estimate in millionths of CNY; not a hard cap")
    parser.add_argument("--model", choices=("qwen-plus", "qwen4-max"), help="Beijing Bailian preset only")
    args = parser.parse_args()
    try:
        report = plan(**vars(args))
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["blockedReason"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
