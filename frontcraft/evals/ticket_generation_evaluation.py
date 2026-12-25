"""Deterministic browser-independent ticket generation and recovery checks."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from engine.provider_transport import provider_request_body
from engine.task_runtime import TaskRuntime
from engine.ticket_live_policy import TICKET_LIVE_RESERVE, TICKET_LIVE_SCOPE
from engine.trusted_ticket import ticket_inputs, ticket_spec
from evals.ticket_generation_fixture import TicketGenerationFixture


CASES = (
    ("把标题改为「晨班工单」", "ready", {"title": "晨班工单"}),
    ("列表改为紧凑，突出处理记录", "ready", {"listDensity": "compact", "reasonEmphasis": "prominent"}),
    ("处理记录标签改为「跟进反馈」", "ready", {"reasonLabel": "跟进反馈"}),
    ("改一下标题", "clarification_required", {}),
    ("增加删除工单按钮", "rejected", {}),
)


def _sequence(database, provider):
    fixture = TicketGenerationFixture(provider)
    config = fixture.config
    reviewed = []

    def confirm(payload, approval, row):
        reviewed.append(provider_request_body(payload, config))
        return True

    runtime = TaskRuntime(database, ticket_live_send=fixture.send, ticket_live_confirm=confirm,
                          ticket_live_provider=provider, ticket_live_model=config.model)
    try:
        project_id = runtime.create_project("工单生成离线验收")["id"]
        contract = runtime.import_contract(project_id, *ticket_inputs())
        run = runtime.start_run(project_id, contract["id"], "生成 B 分栏", "isolated-generation", mode="fixed")
        run_id = run["id"]
        runtime.submit_decision(run_id, run["pendingDecision"]["id"], 1, "B")
        base_id = None
        expected = ticket_spec()
        records = []
        version_count = 0
        for index, (instruction, status, patch) in enumerate(CASES, 1):
            approval = runtime.create_ticket_live_approval(
                run_id, provider, config.model, 1, TICKET_LIVE_RESERVE, list(TICKET_LIVE_SCOPE))
            preview = runtime.preview_ticket_live_model(run_id, approval["id"], instruction, base_id)
            observation = json.loads(preview["payload"]["input"])
            ids = run_id, approval["id"], preview["id"]
            result = runtime.submit_ticket_live_model(*ids)
            passed = (result["status"] == status and result["baseId"] == base_id
                      and runtime.ticket_live_result(*ids) == result and result["versionId"] is None
                      and observation["instruction"] == instruction
                      and ("currentDisplay" in observation) == ("listDensity" in patch)
                      and len(runtime.page_spec_versions(project_id)) == version_count)
            if status == "ready":
                if "listDensity" in patch:
                    expected.setdefault("presentation", {}).update(patch)
                else:
                    expected["page"].update(patch)
                saved = runtime.confirm_ticket_live(*ids, result["review"])
                version_count += 1
                passed = (passed and saved["spec"] == expected and saved["parentId"] == base_id
                          and runtime.confirm_ticket_live(*ids, result["review"]) == saved
                          and runtime.ticket_live_result(*ids)["versionId"] == saved["id"])
                base_id = saved["id"]
            else:
                passed = passed and result["review"] is None and result["spec"] is None
            versions = len(runtime.page_spec_versions(project_id))
            records.append({"provider": provider, "case": index, "status": result["status"], "versions": versions,
                            "bodySha256": hashlib.sha256(fixture.requests[-1]).hexdigest(),
                            "passed": passed and versions == version_count and reviewed == fixture.requests
                            and len(reviewed) == index})
        return records
    finally:
        runtime.close()


def evaluate():
    with TemporaryDirectory() as directory:
        records = [row for provider in ("deepseek", "bailian")
                   for row in _sequence(Path(directory) / (provider + ".sqlite3"), provider)]
    return {"suite": "ticket-generation-fixture-v1", "records": records,
            "realModel": {"status": "not_run", "calls": 0},
            "passed": all(row["passed"] for row in records)}


if __name__ == "__main__":
    report = evaluate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["passed"] else 1)
