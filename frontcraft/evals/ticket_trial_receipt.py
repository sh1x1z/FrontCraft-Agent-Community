"""Offline intake for an operator-reported claim, never proof of provider execution."""

import json
import re

from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_manifest import digest
from evals.ticket_trial_review import approval_summary


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("重复字段")
    return result


def parse_receipt(raw: bytes):
    if not isinstance(raw, bytes) or len(raw) > 4096:
        raise ValueError("单次回执仅接受 4 KiB 以内的 UTF-8 JSON")
    try:
        row = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("单次回执 JSON 无效") from None
    summary = approval_summary()
    binding = {key: summary[key] for key in ("recipient", "model", "requestSha256")}
    fields = {"source", "calls", "status", "usage", "specSha256"} | binding.keys()
    if (not isinstance(row, dict) or row.keys() != fields or row["source"] != "operator-reported"
            or type(row["calls"]) is not int or row["calls"] != 1
            or any(row[key] != value for key, value in binding.items())):
        raise ValueError("回执来源或单次申请不匹配")

    status, usage, spec = row["status"], row["usage"], row["specSha256"]
    if status not in ("ready", "rejected", "invalid", "timeout", "usage_unknown"):
        raise ValueError("回执状态无效")
    if status in ("timeout", "usage_unknown"):
        if usage is not None:
            raise ValueError("未确认用量必须为 null")
    elif (not isinstance(usage, dict) or set(usage) != {"inputTokens", "outputTokens"}
          or any(type(value) is not int or value < 0 for value in usage.values())
          or usage["inputTokens"] > 8192
          or usage["outputTokens"] > summary["maxOutputTokens"]):
        raise ValueError("回执用量无效")
    if status == "ready":
        if not isinstance(spec, str) or not re.fullmatch("[a-f0-9]{64}", spec):
            raise ValueError("就绪回执缺少规格摘要")
    elif spec is not None:
        raise ValueError("未生成结果不得附带规格摘要")
    return {"sourceClass": "operator_reported", "verification": "unverified",
            "status": status, "usage": usage, "specSha256": spec}


def score_claim(raw: bytes):
    """Compare one unverified claim, without populating real-model metrics."""
    receipt = parse_receipt(raw)
    expected = ticket_spec()
    expected["page"]["title"] = "晨班工单"
    known = receipt["usage"] is not None
    return {
        "sourceClass": receipt["sourceClass"], "verification": receipt["verification"],
        "status": receipt["status"],
        "reportedAttempts": 1, "usageKnown": known,
        "matchesExpectedSpec": receipt["specSha256"] == digest(expected) if known else None,
        "eligibleForRealMetrics": False, "retryAllowed": False,
    }


if __name__ == "__main__":
    import sys

    try:
        print(json.dumps(score_claim(sys.stdin.buffer.read(4097)), ensure_ascii=False, indent=2))
    except ValueError as error:
        raise SystemExit(str(error)) from None
