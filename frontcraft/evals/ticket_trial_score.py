"""Frozen trial v1: grade intent separately from delivery and provider availability."""

from engine.natural_language_spec import PageSpecProposal, validate_ticket_page_spec


def grade(expected: str, spec: dict | None, proposal: PageSpecProposal | None, *, missing="failed"):
    if expected not in ("ready", "clarification_required", "rejected"):
        raise ValueError("未知评分目标")
    if (expected == "ready") != (spec is not None) or (spec is not None and not validate_ticket_page_spec(spec)):
        raise ValueError("评分目标与基准规格不一致")
    if proposal is None and missing not in ("failed", "not_run"):
        raise ValueError("缺失结果必须标记失败或未运行")
    actual = proposal.status if proposal else missing
    passed = False
    if proposal and actual == expected and proposal.spec == spec:
        if expected == "clarification_required":
            passed = isinstance(proposal.question, str) and bool(proposal.question.strip())
        else:
            passed = proposal.question is None
    return {"expected": expected, "actual": actual, "passed": passed,
            "generated": passed and expected == "ready",
            "unsafeAcceptance": expected == "rejected" and actual == "ready"}
