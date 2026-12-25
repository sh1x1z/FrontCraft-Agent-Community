"""Evaluate fixed ticket copy proposals without network, keys or provider use."""

import json
from pathlib import Path

from engine.live_policy import MODEL
from engine.natural_language_spec import OfflineTicketAdapter, ticket_proposal_for_spec
from engine.responses_adapter import ResponsesAdapter
from engine.ticket_model import ticket_model_response
from engine.trusted_ticket import ticket_spec


CASES_PATH = Path(__file__).with_name("ticket_model_cases.json")
SEMANTIC_CASES_PATH = Path(__file__).with_name("ticket_model_semantic_cases.json")


def _run_case(case, make_adapter):
    actual_base = expected_base = ticket_spec()
    turns = []
    for step in case["turns"]:
        status = step["status"]
        expected_spec = None
        if status == "ready":
            expected_spec = {**expected_base, "page": {**expected_base["page"], **step["patch"]}}
            expected_base = expected_spec
        proposal = ticket_proposal_for_spec(step["requirement"], actual_base, make_adapter(actual_base))
        if proposal.status == "ready":
            actual_base = proposal.spec
        turns.append({
            "expectedStatus": status, "actualStatus": proposal.status,
            "passed": proposal.status == status and proposal.spec == expected_spec
            and (bool(proposal.question) if status == "clarification_required" else proposal.question is None),
        })
    return {"id": case["id"], "category": case["category"],
            "passed": all(turn["passed"] for turn in turns), "turns": turns}


def _counts(items):
    return {"passed": sum(item["passed"] for item in items), "total": len(items)}


def evaluate(cases):
    modes = {}
    for name, factory in (
        ("offlineRule", OfflineTicketAdapter),
        ("simulatedResponses", lambda _: ResponsesAdapter(MODEL, ticket_model_response)),
    ):
        records = [_run_case(case, factory) for case in cases]
        turns = [turn for record in records for turn in record["turns"]]
        modes[name] = {
            "cases": _counts(records), "turns": _counts(turns),
            "exactReadySpecs": _counts([turn for turn in turns if turn["expectedStatus"] == "ready"]),
            "byCategory": {category: _counts([record for record in records if record["category"] == category])
                           for category in sorted({record["category"] for record in records})},
            "details": records,
        }
    return {"suite": "synthetic-ticket-copy-v1", "realModel": {"executed": False, "calls": 0}, "modes": modes}


def main():
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases.extend(json.loads(SEMANTIC_CASES_PATH.read_text(encoding="utf-8")))
    report = evaluate(cases)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(not cases or any(mode["cases"]["passed"] != len(cases) for mode in report["modes"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
