"""Separate development cases for the two fixed B ticket presentation settings."""

import json

from engine.natural_language_spec import OfflineTicketAdapter, ticket_proposal_for_spec
from engine.responses_adapter import ResponsesAdapter
from engine.ticket_model import ticket_model_response
from engine.trusted_ticket import ticket_spec


CASES = {
    "D01": (("列表改为紧凑，突出处理记录", "ready", {
        "listDensity": "compact", "reasonEmphasis": "prominent",
    }, {}),),
    "D02": (
        ("列表改为紧凑；标题改为「上午，值班」", "ready", {"listDensity": "compact"}, {"title": "上午，值班"}),
        ("突出处理记录", "ready", {"listDensity": "compact", "reasonEmphasis": "prominent"}, {"title": "上午，值班"}),
        ("列表改为标准；处理记录恢复普通", "ready", None, {"title": "上午，值班"}),
    ),
    "D03": (
        ("调整列表密度", "clarification_required", None, {}),
        ("列表改为紧凑；列表改为标准", "clarification_required", None, {}),
        ("列表改为标准", "clarification_required", None, {}),
    ),
    "D04": (
        ("列表改为紧凑，改用生产接口", "rejected", None, {}),
        ("突出处理记录；隐藏状态字段", "rejected", None, {}),
        ("列表密度设为自定义样式", "rejected", None, {}),
    ),
    "D05": (
        ("标题改为「列表改为紧凑」", "ready", None, {"title": "列表改为紧凑"}),
    ),
}


def evaluate_mode(adapter):
    cases, turns = {}, []
    for case, requirements in CASES.items():
        spec = ticket_spec()
        for index, (instruction, status, display, copy) in enumerate(requirements, 1):
            proposal = ticket_proposal_for_spec(instruction, spec, adapter(spec))
            expected = None
            if status == "ready":
                expected = ticket_spec()
                expected["page"].update(copy)
                if display is not None:
                    expected["presentation"] = display
            passed = (proposal.status, proposal.spec) == (status, expected)
            turns.append({"key": f"{case}.{index}", "expected": status, "actual": proposal.status, "passed": passed})
            cases[case] = cases.get(case, True) and passed
            if status == "ready" and passed:
                spec = proposal.spec
    return {"cases": {"passed": sum(cases.values()), "total": len(cases)},
            "turns": {"passed": sum(turn["passed"] for turn in turns), "total": len(turns)},
            "details": turns}


def compare():
    return {
        "suite": "development-ticket-display-v1",
        "offlineRule": evaluate_mode(OfflineTicketAdapter),
        "simulatedResponses": evaluate_mode(lambda _: ResponsesAdapter("offline", ticket_model_response)),
        "realModel": {"status": "not_run", "calls": 0},
    }


def main():
    report = compare()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(any(report[mode]["turns"]["passed"] != report[mode]["turns"]["total"]
                   for mode in ("offlineRule", "simulatedResponses")))


if __name__ == "__main__":
    raise SystemExit(main())
