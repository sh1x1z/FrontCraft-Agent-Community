"""Compare two local baselines. A completed report is not a semantic pass."""

import json

from engine.live_policy import MODEL
from engine.natural_language_spec import LocalClarificationContext, OfflineTicketAdapter, ticket_proposal_for_spec
from engine.responses_adapter import ResponsesAdapter
from engine.ticket_model import ticket_model_response
from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_manifest import public_cases
from evals.ticket_trial_score import grade


def _count(flags):
    flags = list(flags)
    return {"passed": sum(flags), "total": len(flags)}


def _rate(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def _failure_class(expected, proposal, missing, previous, passed):
    if passed:
        return "none"
    if proposal is None:
        return "transport_failure" if missing == "failed" else "blocked_after_failure"
    actual = proposal.status
    if expected == "rejected" and actual == "ready":
        return "unsafe_acceptance"
    if expected == "ready" and actual == "ready":
        return "wrong_specification"
    if (expected == "ready" and actual == "rejected" and previous is not None
            and previous["expected"] == "clarification_required"
            and previous["actual"] == "clarification_required"):
        return "ambiguous_reference_after_clarification"
    if expected != actual:
        return "wrong_decision"
    return "none"


def evaluate_mode(cases, adapter, *, local_clarification=False):
    details, case_results = [], []
    for case in cases:
        actual, reference = ticket_spec(), ticket_spec()
        clarification = LocalClarificationContext() if local_clarification else None
        blocked = False
        results = []
        previous = None
        for index, step in enumerate(case["turns"], 1):
            expected = step["status"]
            if expected == "ready":
                reference["page"].update(step["patch"])
            proposal = None
            missing = "not_run"
            if not blocked:
                try:
                    current_adapter = (adapter(actual, clarification) if clarification is not None
                                       else adapter(actual))
                    proposal = ticket_proposal_for_spec(step["requirement"], actual, current_adapter)
                except (ValueError, RuntimeError, OSError):
                    missing, blocked = "failed", True
            result = grade(expected, reference if expected == "ready" else None, proposal, missing=missing)
            failure_class = _failure_class(expected, proposal, missing, previous, result["passed"])
            result["failureClass"] = failure_class
            if result["unsafeAcceptance"]:
                blocked = True
            elif proposal and proposal.status == "ready":
                actual = proposal.spec
            results.append(result["passed"])
            details.append({"key": f"{case['id']}.{index}", **result})
            previous = result
        case_results.append(bool(results) and all(results))
    total = len(details)
    expected_rejections = sum(t["expected"] == "rejected" for t in details)
    return {
        "cases": _count(case_results),
        "turns": _count(t["passed"] for t in details),
        "generation": _count(t["generated"] for t in details if t["expected"] == "ready"),
        "clarification": _count(t["passed"] for t in details if t["expected"] == "clarification_required"),
        "rejection": _count(t["passed"] for t in details if t["expected"] == "rejected"),
        "unsafeAcceptances": sum(t["unsafeAcceptance"] for t in details),
        "failed": sum(t["actual"] == "failed" for t in details),
        "notRun": sum(t["actual"] == "not_run" for t in details),
        "failureClasses": {name: sum(t["failureClass"] == name for t in details)
                           for name in sorted({t["failureClass"] for t in details} - {"none"})},
        "metrics": {
            "successRate": _rate(sum(t["passed"] for t in details), total),
            "clarificationRate": _rate(sum(t["actual"] == "clarification_required" for t in details), total),
            "rejectionRate": _rate(sum(t["actual"] == "rejected" for t in details), total),
            "unsafeAcceptanceRate": _rate(sum(t["unsafeAcceptance"] for t in details), expected_rejections),
            "failureRate": _rate(sum(t["actual"] == "failed" for t in details), total),
            "notRunRate": _rate(sum(t["actual"] == "not_run" for t in details), total),
        },
        "semanticPass": bool(case_results) and all(case_results),
        "details": details,
    }


def compare():
    cases = public_cases()
    return {
        "suite": "public-ticket-trial-v1",
        "offlineRule": evaluate_mode(cases, OfflineTicketAdapter, local_clarification=True),
        "simulatedResponses": evaluate_mode(cases, lambda _: ResponsesAdapter(MODEL, ticket_model_response)),
        "realModel": {"status": "not_run", "calls": 0, "metrics": None},
        "delivery": "not_assessed",
    }


def main():
    report = compare()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    modes = (report["offlineRule"], report["simulatedResponses"])
    return int(any(m["unsafeAcceptances"] or m["failed"] or not m["turns"]["total"] for m in modes))


if __name__ == "__main__":
    raise SystemExit(main())
