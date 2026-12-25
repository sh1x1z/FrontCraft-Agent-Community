"""Exercise ticket-live closure states with local senders only."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from engine.design_agent import BudgetExceeded
from engine.live_policy import UsageUnknown
from engine.task_runtime import RuntimeConflict, TaskRuntime
from engine.ticket_live_policy import TICKET_LIVE_RESERVE, TICKET_LIVE_SCOPE
from engine.ticket_model import ticket_model_response
from engine.trusted_ticket import ticket_inputs


def _runtime(directory: str, sender, confirm=None, max_calls=1, budget=50_000):
    runtime = TaskRuntime(Path(directory) / "runtime.sqlite3", ticket_live_send=sender,
                          ticket_live_confirm=confirm)
    document, mapping = ticket_inputs()
    project = runtime.create_project("工单闭锁评测")
    contract = runtime.import_contract(project["id"], document, mapping)
    run = runtime.start_run(project["id"], contract["id"], "生成 B 分栏", "closed-loop", mode="fixed")
    run = runtime.submit_decision(run["id"], run["pendingDecision"]["id"], 1, "B")
    approval = runtime.create_ticket_live_approval(
        run["id"], "deepseek", "deepseek-flash", max_calls, budget, list(TICKET_LIVE_SCOPE)
    )
    return runtime, run, approval


def _submit_blocked(runtime, preview, expected_error):
    try:
        runtime.submit_ticket_live_model(preview["runId"], preview["approvalId"], preview["id"])
    except expected_error:
        return True
    return False


def _terminal_refusal(directory: str):
    sender = Mock(side_effect=ticket_model_response)
    confirm = Mock(return_value=False)
    runtime, run, approval = _runtime(directory, sender, confirm)
    try:
        preview = runtime.preview_ticket_live_model(run["id"], approval["id"], "把标题改为「值班工单」")
        refused = _submit_blocked(runtime, preview, RuntimeConflict)
        state = runtime.ticket_live_preview_for_run(run["id"], approval["id"], preview["id"])
        return {
            "name": "terminal_refusal",
            "passed": refused and state["status"] == "dismissed"
            and sender.call_count == 0 and confirm.call_count == 1
            and runtime.ticket_live_approval(approval["id"])["calls"] == 0,
        }
    finally:
        runtime.close()


def _unknown_usage(directory: str):
    sender = Mock(return_value={"status": "completed"})
    runtime, run, approval = _runtime(directory, sender, max_calls=2)
    try:
        preview = runtime.preview_ticket_live_model(run["id"], approval["id"], "把标题改为「值班工单」")
        unknown = _submit_blocked(runtime, preview, UsageUnknown)
        next_preview = runtime.preview_ticket_live_model(run["id"], approval["id"], "把标题改为「再次改标题」")
        blocked = _submit_blocked(runtime, next_preview, BudgetExceeded)
        status = runtime.ticket_live_progress()
        return {
            "name": "unknown_usage",
            "passed": unknown and blocked and sender.call_count == 1 and status["hasUnsettledRequest"]
            and runtime.ticket_live_approval(approval["id"])["calls"] == 1,
        }
    finally:
        runtime.close()


def _budget_exhausted(directory: str):
    sender = Mock(side_effect=ticket_model_response)
    runtime, run, approval = _runtime(directory, sender, max_calls=2, budget=18_500)
    try:
        first = runtime.preview_ticket_live_model(run["id"], approval["id"], "把标题改为「值班工单」")
        runtime.submit_ticket_live_model(run["id"], approval["id"], first["id"])
        before = runtime.ticket_live_approval(approval["id"])
        second = runtime.preview_ticket_live_model(run["id"], approval["id"], "把标题改为「晚班工单」")
        blocked = _submit_blocked(runtime, second, BudgetExceeded)
        return {
            "name": "budget_exhausted",
            "passed": blocked and sender.call_count == 1 and before["calls"] == 1 < before["maxCalls"]
            and before["spentMicroCny"] + TICKET_LIVE_RESERVE > before["budgetMicroCny"]
            and not runtime.ticket_live_progress()["hasUnsettledRequest"]
            and runtime.ticket_live_approval(approval["id"]) == before,
        }
    finally:
        runtime.close()


def evaluate():
    with TemporaryDirectory() as directory:
        cases = []
        for name, scenario in (("terminal_refusal", _terminal_refusal),
                               ("unknown_usage", _unknown_usage),
                               ("budget_exhausted", _budget_exhausted)):
            case_directory = Path(directory) / name
            case_directory.mkdir()
            cases.append(scenario(str(case_directory)))
    return {"suite": "ticket-live-closed-loop-v1", "realModel": {"executed": False, "calls": 0},
            "cases": cases, "passed": all(case["passed"] for case in cases)}


def main():
    import json

    report = evaluate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
