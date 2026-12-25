"""Offline-only review of the fixed G158 request. Never grants permission to send."""

import argparse
import json
from datetime import date

from engine.deepseek import request_body
from engine.live_policy import MODEL
from engine.natural_language_spec import ticket_observation
from engine.responses_adapter import build_request
from engine.ticket_cost_preflight import CostPreflight, check_cost_preflight
from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_manifest import digest


SINGLE_REQUEST_CAP_EVIDENCE_FIELDS = frozenset({
    "source", "verifiedAt", "model", "currency", "scope", "enforced",
    "hardCapMicroCny", "appliesTo",
})


def validate_cap_evidence_shape(evidence):
    """Validate the closed, redacted envelope; semantic trust is checked separately."""
    if not isinstance(evidence, dict) or set(evidence) != SINGLE_REQUEST_CAP_EVIDENCE_FIELDS:
        raise ValueError("单次费用证据字段不符合脱敏格式")
    text_fields = ("source", "verifiedAt", "model", "currency", "scope", "appliesTo")
    if any(not isinstance(evidence[field], str) or not evidence[field]
           or len(evidence[field]) > 80 or any(ord(char) < 32 for char in evidence[field])
           for field in text_fields):
        raise ValueError("单次费用证据字段不符合脱敏格式")
    if type(evidence["enforced"]) is not bool:
        raise ValueError("单次费用证据字段不符合脱敏格式")
    if type(evidence["hardCapMicroCny"]) is not int or evidence["hardCapMicroCny"] <= 0:
        raise ValueError("单次费用证据字段不符合脱敏格式")
    return dict(evidence)


def review_cap_evidence(evidence):
    """Check claimed applicability while keeping unverified operator evidence blocked."""
    evidence = validate_cap_evidence_shape(evidence)
    try:
        verified_at = date.fromisoformat(evidence["verifiedAt"])
    except ValueError:
        return {"status": "blocked", "reason": "verification_date_invalid",
                "realCallAllowed": False}
    if verified_at.isoformat() != evidence["verifiedAt"]:
        reason = "verification_date_invalid"
    elif verified_at > date.today():
        reason = "verification_date_in_future"
    elif evidence["source"] not in ("provider_console", "official_documentation"):
        reason = "evidence_source_unrecognized"
    elif evidence["model"] != "deepseek-flash":
        reason = "evidence_model_mismatch"
    elif evidence["currency"] != "CNY":
        reason = "evidence_currency_mismatch"
    elif evidence["scope"] != "single_request":
        reason = "evidence_scope_not_single_request"
    elif evidence["appliesTo"] != "responses_api":
        reason = "evidence_api_mismatch"
    elif evidence["enforced"] is not True:
        reason = "evidence_enforcement_not_claimed"
    else:
        reason = "evidence_source_not_independently_verified"
    return {"status": "blocked", "reason": reason, "realCallAllowed": False}


def review_control(control, estimate):
    """Classify public control semantics without treating a scenario as a bound."""
    if estimate is not None and (type(estimate) is not int or estimate < 0):
        raise ValueError("费用估值必须是非负微元或未知")
    local_estimate = estimate if estimate is not None else 0
    if control is None:
        return check_cost_preflight(local_estimate)
    if (not isinstance(control, dict) or set(control) != {"scope", "microCny", "enforced"}
            or control["scope"] not in ("warning", "cumulative", "single_request")
            or type(control["microCny"]) is not int or control["microCny"] <= 0
            or type(control["enforced"]) is not bool):
        raise ValueError("费用证据必须是脱敏的人民币控制摘要")
    scope = control["scope"]
    if scope == "cumulative":
        check_cost_preflight(local_estimate)
        return CostPreflight("blocked", "cumulative_limit_not_single_request", local_estimate)
    if scope == "warning":
        return check_cost_preflight(local_estimate, {"budget_warning_micro_cny": control["microCny"]})
    if scope == "single_request":
        reason = ("single_request_cap_claim_unverified" if control["enforced"]
                  else "single_request_cap_not_enforced")
        return CostPreflight("blocked", reason, local_estimate, control["microCny"])
    if estimate is None:
        return CostPreflight("blocked", "input_token_bound_unverified", 0,
                             control["microCny"])
    return check_cost_preflight(estimate, {
        "scope": scope, "currency": "CNY", "enforced": control["enforced"],
        "hard_cap_micro_cny": control["microCny"],
    })


REQUEST_SHA256 = "3f106558c5cd6daf21aa956374a811e69ba6e20e4b7de9bf954eca45b4a76e00"
INSTRUCTION = "把标题改为「晨班工单」"
RECIPIENT = "https://api.deepseek.com/responses"


def fixed_request():
    return build_request(MODEL, "ticket_page_spec", INSTRUCTION, ticket_observation(ticket_spec(), INSTRUCTION))


def request_differences(payload):
    """Report categories only; never echo unexpected fields or user text."""
    differences = []
    if payload.get("model") != "deepseek-flash":
        differences.append("model")
    try:
        fields = json.loads(payload.get("input"))
    except (ValueError, TypeError, RecursionError):
        fields = None
    if not isinstance(fields, dict) or set(fields) != {"instruction", "operations", "layout", "fields", "currentCopy"}:
        differences.append("input_fields")
    if digest(payload) != REQUEST_SHA256:
        differences.append("body_sha256")
    return differences


def estimate_request(payload, *, assumed_input_tokens=None):
    """Return an explicitly hypothetical peak/cache-miss scenario, never a bound."""
    if request_differences(payload):
        raise ValueError("与固定试跑申请不符")
    if (assumed_input_tokens is not None
            and (type(assumed_input_tokens) is not int or assumed_input_tokens < 0)):
        raise ValueError("假设输入 token 数必须是非负整数")
    output = payload["max_output_tokens"]
    amount = None if assumed_input_tokens is None else assumed_input_tokens * 2 + output * 8
    return {
        "bodyBytes": len(request_body(payload)),
        "assumedInputTokens": assumed_input_tokens,
        "estimatedMicroCny": amount,
        "maxOutputTokens": output,
        "inputTokenBasis": "unknown" if assumed_input_tokens is None else "hypothetical_only",
        "estimateIsUpperBound": False,
        "tariffDate": "2026-12-22",
    }


def approval_summary(control=None, *, evidence=None):
    payload = fixed_request()
    estimate = estimate_request(payload)
    cost = review_control(control, estimate["estimatedMicroCny"])
    request_sha256 = digest(payload)
    summary = {
        "reviewType": "offline_preflight_only",
        "recipient": RECIPIENT, "method": "POST", "model": payload["model"],
        "requestSha256": request_sha256, **estimate, "maxCalls": 1, "retries": 0,
        "requestLock": {
            "recipient": RECIPIENT, "model": payload["model"],
            "bodySha256": request_sha256, "maxCalls": 1, "retries": 0,
            "matchesFixedRequest": not request_differences(payload),
        },
        "singleRequestCapMicroCny": cost.provider_hard_cap_micro_cny,
        "costStatus": cost.status, "costReason": cost.reason,
        "evidenceSourceVerified": False, "credentialsRead": False,
        "requestSent": False, "approvalRequired": True, "realCallAllowed": False,
    }
    if evidence is not None:
        summary["evidenceReview"] = review_cap_evidence(evidence)
    return summary


def acknowledge_offline_review(summary, typed_request_sha256, *, control=None, evidence=None):
    """Record an offline checksum acknowledgment without authorizing a live call."""
    try:
        expected = approval_summary(control, evidence=evidence)
        # Canonical JSON distinguishes true from 1 and false from 0.
        matches = isinstance(summary, dict) and request_body(summary) == request_body(expected)
    except (ValueError, TypeError, RecursionError):
        matches = False
    if not matches or not isinstance(typed_request_sha256, str) or typed_request_sha256 != REQUEST_SHA256:
        return {"status": "blocked", "reason": "offline_confirmation_mismatch",
                "realCallAllowed": False}
    return {"status": "offline_review_acknowledged", "requestSha256": REQUEST_SHA256,
            "realCallAllowed": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description="固定工单请求离线审阅，不发送请求")
    parser.add_argument("--confirm-offline", action="store_true", help="预览合成请求并核对 SHA-256")
    args = parser.parse_args(argv)
    summary = approval_summary()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not args.confirm_offline:
        return 0
    payload = fixed_request()
    if request_differences(payload):
        raise SystemExit("固定申请已变化，取消离线审阅")
    print("仅离线核对，不授权调用。请检查完整合成请求，输入上方 SHA-256，直接回车取消：")
    print(request_body(payload).decode("utf-8"))
    try:
        typed_hash = input()
    except (EOFError, KeyboardInterrupt):
        typed_hash = None
    result = acknowledge_offline_review(summary, typed_hash)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "offline_review_acknowledged" else 1


if __name__ == "__main__":
    raise SystemExit(main())
