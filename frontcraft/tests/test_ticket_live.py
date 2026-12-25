import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from engine.design_agent import BudgetExceeded
from engine.task_runtime import RuntimeConflict, SettledTicketFailure, TaskRuntime
from engine.ticket_live_policy import TICKET_LIVE_SCOPE, TicketLiveConflict
from engine.ticket_model import ticket_model_response
from engine.trusted_ticket import ticket_inputs


class TicketLiveTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.runtime = TaskRuntime(Path(self.directory.name) / "runtime.sqlite3",
                                   ticket_live_send=ticket_model_response)
        self.addCleanup(self.runtime.close)
        document, mapping = ticket_inputs()
        project = self.runtime.create_project("工单真实链路隔离")
        contract = self.runtime.import_contract(project["id"], document, mapping)
        run = self.runtime.start_run(project["id"], contract["id"], "生成 B 分栏", "ticket-live-test", mode="fixed")
        self.run = self.runtime.submit_decision(run["id"], run["pendingDecision"]["id"], 1, "B")

    def approval(self):
        return self.runtime.create_ticket_live_approval(
            self.run["id"], "deepseek", "deepseek-flash", 1, 50_000, list(TICKET_LIVE_SCOPE)
        )

    def submit_title(self, requirement, title="巡查"):
        ids = self.run["id"], self.approval()["id"]
        preview = self.runtime.preview_ticket_live_model(*ids, requirement)
        arguments = {"decision": "generate", "question": None,
                     "page": {"title": title, "description": None, "reasonLabel": None}}
        reply = {"status": "completed", "usage": {"input_tokens": 31, "output_tokens": 7},
                 "output": [{"type": "function_call", "name": "decide_ticket_page_spec",
                             "arguments": json.dumps(arguments)}]}
        ids = *ids, preview["id"]
        with patch.object(self.runtime, "_ticket_live_send", return_value=reply) as sender:
            result = self.runtime.submit_ticket_live_model(*ids)
            sender.assert_called_once_with(preview["payload"])
        return ids, result

    def assert_settled_failure(self, text, output, reason):
        run, approval = self.run["id"], self.approval()["id"]
        preview = self.runtime.preview_ticket_live_model(run, approval, text)
        reply = {"status": "completed", "usage": {"input_tokens": 31, "output_tokens": 7}, "output": output}
        with patch.object(self.runtime, "_ticket_live_send", return_value=reply) as sender:
            with self.assertRaises(SettledTicketFailure) as caught:
                self.runtime.submit_ticket_live_model(run, approval, preview["id"])
            self.assertEqual(caught.exception.reason, reason)
            sender.assert_called_once()
        snapshot = self.runtime.ticket_live_approval(approval)
        self.assertEqual((snapshot["calls"], snapshot["spentMicroCny"]), (1, 118))
        self.assertIsNone(self.runtime.latest_ticket_live_request(run)["recoverable"])
        self.assertEqual(self.runtime.page_spec_versions(self.run["projectId"]), [])

    def test_rejection_with_question_or_copy_is_never_a_valid_rejection(self):
        for title, question in ((None, "为什么"), ("未批准", None), ("", None)):
            arguments = {"decision": "reject", "question": question,
                         "page": {"title": title, "description": None, "reasonLabel": None}}
            call = {"type": "function_call", "name": "decide_ticket_page_spec",
                    "arguments": json.dumps(arguments)}
            with self.subTest(title=title, question=question):
                self.assert_settled_failure("改用另一个工单查询接口", [call], "settled_decision_conflict")

    def test_mixed_layout_failure_keeps_diagnostics_separate(self):
        text = "把分栏改成上下布局，标题改为「周报」"
        self.assert_settled_failure(text, [], "settled_tool_shape")
        invalid = {"type": "function_call", "name": "decide_ticket_page_spec", "arguments": "{}"}
        self.assert_settled_failure(text, [invalid], "settled_invalid_result")

    def test_partial_ready_cannot_be_reviewed_or_saved(self):
        for text in ("把标题改成「巡查」；顺便加一个负责人筛选器",
                     "不用改布局但是请新增负责人筛选器，标题改成「巡查」",
                     "标题改为「巡查」，把分栏换为上下布局",
                     "把分栏改成上下布局，标题改为「巡查」",
                     "标题改为「巡查」并新增批量关闭工单的按钮",
                     "新增一列客户电话\n标题改为「巡查」",
                     "标题改为「巡查」;改用另一个工单查询接口"):
            with self.subTest(text=text):
                ids, result = self.submit_title(text)
                self.assertEqual(result["status"], "rejected")
                self.assertTrue(result["scopeBlocked"])
                self.assertEqual((result["spec"], result["review"], result["changes"]), (None, None, []))
                self.assertEqual(result["usage"], {"inputTokens": 31, "outputTokens": 7})
                self.assertEqual(result, self.runtime.ticket_live_result(*ids))
                with self.assertRaises(RuntimeConflict):
                    self.runtime.confirm_ticket_live(*ids, {})
        self.assertEqual(self.runtime.page_spec_versions(self.run["projectId"]), [])

    def test_direct_version_save_rechecks_mixed_request(self):
        spec = self.runtime._ticket_proposal_base(self.run["id"], None)
        spec["page"]["title"] = "巡查"
        with self.assertRaisesRegex(RuntimeConflict, "超出"):
            self.runtime.save_page_spec_version(self.run["projectId"], "标题改为「巡查」；增加筛选器", spec)
        self.assertEqual(self.runtime.page_spec_versions(self.run["projectId"]), [])

    def test_live_scope_preserves_copy_literals_and_supported_paraphrases(self):
        for text, title in (("标题改为「加一个负责人筛选器；新增按钮」", "加一个负责人筛选器；新增按钮"),
                            ("不要修改布局也不要加按钮，只把标题改成「巡查」", "巡查"),
                            ("请让标题显示为“巡查”，不要新增按钮", "巡查"),
                            ("标题改为「巡查」，其余保持不动", "巡查")):
            with self.subTest(text=text):
                _, result = self.submit_title(text, title)
                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["spec"]["page"]["title"], title)

    def test_historical_partial_version_readable_but_not_deliverable(self):
        project = self.run["projectId"]
        with patch("engine.task_runtime.ticket_scope_violation", return_value=False):
            ids, old = self.submit_title("标题改为「巡查」；新增负责人筛选器")
            saved = self.runtime.confirm_ticket_live(*ids, old["review"])
            child = self.runtime.restore_page_spec_version(project, saved["id"])
        self.assertEqual(self.runtime.page_spec_version(project, saved["id"]), saved)
        with self.assertRaises(RuntimeConflict):
            self.runtime.confirm_ticket_live(*ids, old["review"])
        for version in (saved, child):
            with self.assertRaisesRegex(RuntimeConflict, "超出"):
                self.runtime.check_page_spec(version["id"])
            with self.assertRaisesRegex(RuntimeConflict, "超出"):
                self.runtime.export_page_spec(version["id"], ids[0], "prior-check")
            with self.assertRaisesRegex(RuntimeConflict, "超出"):
                self.runtime.restore_page_spec_version(project, version["id"])
            with self.assertRaisesRegex(RuntimeConflict, "超出"):
                self.runtime.preview_ticket_live_model(ids[0], self.approval()["id"], "标题改为「值班」", version["id"])

    def test_live_copy_only_preview_does_not_send_existing_display(self):
        run_id = self.run["id"]
        base = self.runtime._ticket_proposal_base(run_id, None)
        base["presentation"] = {"listDensity": "compact"}
        saved = self.runtime.save_page_spec_version(self.run["projectId"], "列表紧凑", base, proposal_run_id=run_id)
        record = self.runtime.preview_ticket_live_model(
            run_id, self.approval()["id"], "把标题改为「值班工单」", saved["id"])
        self.assertNotIn("currentDisplay", record["payload"]["input"])

    def test_ticket_live_uses_an_independent_ledger_and_normalizes_fixture_response(self):
        approval = self.approval()
        preview = self.runtime.preview_ticket_live_model(self.run["id"], approval["id"], "把标题改为「值班工单」")
        self.assertEqual(preview["mode"], "ticket-live")
        result = self.runtime.submit_ticket_live_model(self.run["id"], approval["id"], preview["id"])
        self.assertEqual(result["mode"], "ticket-live")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["review"]["mode"], "ticket-live")
        simulated = self.runtime._ticket_review(
            self.run["id"], None, self.runtime._ticket_proposal_base(self.run["id"], None),
            "把标题改为「值班工单」", result["changes"], request_id=preview["id"])
        self.assertNotEqual(result["review"]["confirmation"], simulated["confirmation"])
        self.assertEqual(self.runtime.ticket_live_approval(approval["id"])["calls"], 1)
        self.assertIsNone(self.runtime.connection.execute(
            "SELECT id FROM model_approvals WHERE id = ?", (approval["id"],)
        ).fetchone())

    def test_configured_transport_restart_requires_new_approval_but_preserves_review(self):
        run_id = self.run["id"]
        sender, confirm = Mock(wraps=ticket_model_response), Mock(return_value=True)
        options = dict(ticket_live_send=sender, ticket_live_confirm=confirm,
                       ticket_live_provider="bailian", ticket_live_model="qwen-plus")
        first = TaskRuntime(self.runtime.db_path, **options)
        try:
            approval = first.create_ticket_live_approval(
                run_id, "bailian", "qwen-plus", 2, 50_000, list(TICKET_LIVE_SCOPE))
            ids = run_id, approval["id"]
            before = first.preview_ticket_live_model(*ids, "把标题改为「晨班」")
            result = first.submit_ticket_live_model(*ids, before["id"])
            pending = first.preview_ticket_live_model(*ids, "把标题改为「晚班」")
        finally:
            first.close()
        restarted = TaskRuntime(self.runtime.db_path, **options)
        self.addCleanup(restarted.close)
        with self.assertRaisesRegex(RuntimeConflict, "重新审批"):
            restarted.submit_ticket_live_model(*ids, pending["id"])
        with self.assertRaisesRegex(RuntimeConflict, "重新审批"):
            restarted.preview_ticket_live_model(*ids, "把标题改为「午班」")
        self.assertTrue(restarted.ticket_live_approval_for_run(*ids)["requiresReapproval"])
        self.assertEqual(restarted.ticket_live_result(*ids, before["id"]), result)
        self.assertTrue(restarted.confirm_ticket_live(*ids, before["id"], result["review"])["fromLiveProposal"])
        sender.assert_called_once()
        confirm.assert_called_once()

    def test_unused_preview_cannot_hide_a_settled_unsaved_result(self):
        run_id = self.run["id"]
        first, second = self.approval(), self.approval()
        preview = self.runtime.preview_ticket_live_model(run_id, first["id"], "把标题改为「晨班」")
        result = self.runtime.submit_ticket_live_model(run_id, first["id"], preview["id"])
        newer = self.runtime.preview_ticket_live_model(run_id, second["id"], "把标题改为「夜班」")
        snapshot = self.runtime.latest_ticket_live_request(run_id)
        self.assertEqual(snapshot["request"]["id"], newer["id"])
        self.assertEqual(snapshot["recoverable"]["request"]["id"], preview["id"])
        self.runtime.dismiss_ticket_live_model(run_id, second["id"], newer["id"])
        snapshot = self.runtime.latest_ticket_live_request(run_id)
        self.assertEqual(snapshot["request"]["status"], "dismissed")
        self.assertEqual(snapshot["recoverable"]["approval"]["id"], first["id"])
        self.runtime.confirm_ticket_live(run_id, first["id"], preview["id"], result["review"])
        self.assertIsNone(self.runtime.latest_ticket_live_request(run_id)["recoverable"])

    def test_duplicate_settlement_cannot_charge_twice_or_replace_a_proposal(self):
        approval_id = self.approval()["id"]
        run_id = self.run["id"]
        preview = self.runtime.preview_ticket_live_model(run_id, approval_id, "把标题改为「早班工单」")
        request_id = preview["id"]
        result = self.runtime.submit_ticket_live_model(run_id, approval_id, request_id)
        query = "SELECT charge, usage_json, proposal_json FROM ticket_live_attempts WHERE request_id = ?"
        original = tuple(self.runtime.connection.execute(query, (request_id,)).fetchone())
        self.assertIsNotNone(original[2])
        self.assertGreater(original[0], 0)

        observer = TaskRuntime(self.runtime.db_path)
        self.addCleanup(observer.close)
        for usage in (result["usage"], {"inputTokens": 100, "outputTokens": 20}):
            with self.subTest(usage=usage):
                with self.assertRaisesRegex(TicketLiveConflict, "已结算"):
                    observer.ticket_live.settle(approval_id, request_id, usage, {"status": "rejected"})
                self.assertEqual(tuple(observer.connection.execute(query, (request_id,)).fetchone()), original)
                approval = observer.ticket_live_approval(approval_id)
                self.assertEqual((approval["calls"], approval["spentMicroCny"]), (1, original[0]))

    def test_zero_usage_without_proposal_is_already_settled(self):
        approval_id = self.approval()["id"]
        preview = self.runtime.preview_ticket_live_model(self.run["id"], approval_id, "把标题改为「早班」")
        ledger = self.runtime.ticket_live
        ledger.reserve(approval_id, preview["id"], preview["sourceHash"])
        ledger.settle(approval_id, preview["id"], {"inputTokens": 0, "outputTokens": 0})
        self.assertFalse(ledger.has_unsettled_request())
        with self.assertRaisesRegex(TicketLiveConflict, "已结算"):
            ledger.settle(approval_id, preview["id"], {"inputTokens": 5, "outputTokens": 1})
        self.assertEqual(ledger.snapshot(approval_id)["spentMicroCny"], 0)

    def test_ticket_live_is_blocked_when_sender_is_not_configured(self):
        runtime = TaskRuntime(":memory:")
        self.addCleanup(runtime.close)
        with self.assertRaisesRegex(RuntimeConflict, "尚未启用"):
            runtime.create_ticket_live_approval("run", "deepseek", "deepseek-flash", 1, 50_000,
                                               list(TICKET_LIVE_SCOPE))

    def test_unknown_usage_leaves_independent_request_unsettled(self):
        self.runtime.close()
        self.runtime = TaskRuntime(Path(self.directory.name) / "unknown.sqlite3",
                                   ticket_live_send=lambda payload: {"status": "completed"})
        self.addCleanup(self.runtime.close)
        document, mapping = ticket_inputs()
        project = self.runtime.create_project("未知用量")
        contract = self.runtime.import_contract(project["id"], document, mapping)
        run = self.runtime.start_run(project["id"], contract["id"], "生成 B 分栏", "unknown", mode="fixed")
        run = self.runtime.submit_decision(run["id"], run["pendingDecision"]["id"], 1, "B")
        approval = self.runtime.create_ticket_live_approval(
            run["id"], "deepseek", "deepseek-flash", 2, 50_000, list(TICKET_LIVE_SCOPE)
        )
        preview = self.runtime.preview_ticket_live_model(run["id"], approval["id"], "把标题改为「值班工单」")
        with self.assertRaisesRegex(RuntimeError, "用量未知"):
            self.runtime.submit_ticket_live_model(run["id"], approval["id"], preview["id"])
        next_preview = self.runtime.preview_ticket_live_model(run["id"], approval["id"], "把标题改为「再次改标题」")
        with self.assertRaises(BudgetExceeded):
            self.runtime.submit_ticket_live_model(run["id"], approval["id"], next_preview["id"])

    def test_head_changed_while_waiting_for_terminal_does_not_send(self):
        run_id = self.run["id"]
        approval = self.approval()
        preview = self.runtime.preview_ticket_live_model(run_id, approval["id"], "把标题改为「夜班工单」")

        def confirm(*args):
            base = self.runtime._ticket_proposal_base(run_id, None)
            self.runtime.save_page_spec_version(self.run["projectId"], "固定模板", base, proposal_run_id=run_id)
            return True

        self.runtime._ticket_live_confirm = confirm
        self.runtime._ticket_live_send = Mock(wraps=ticket_model_response)
        with self.assertRaisesRegex(RuntimeConflict, "最新确认版本"):
            self.runtime.submit_ticket_live_model(run_id, approval["id"], preview["id"])
        self.runtime._ticket_live_send.assert_not_called()

    def test_reservation_rechecks_other_approvals_after_terminal_wait(self):
        first, second = self.approval(), self.approval()
        run_id = self.run["id"]
        pending = self.runtime.preview_ticket_live_model(run_id, first["id"], "把标题改为「早班」")
        waiting = self.runtime.preview_ticket_live_model(run_id, second["id"], "把标题改为「晚班」")

        def confirm(*args):
            self.runtime.ticket_live.reserve(first["id"], pending["id"], pending["sourceHash"])
            return True

        sender = Mock(side_effect=ticket_model_response)
        observer = TaskRuntime(self.runtime.db_path, ticket_live_send=sender, ticket_live_confirm=confirm)
        self.addCleanup(observer.close)
        with self.assertRaisesRegex(BudgetExceeded, "未结算"):
            observer.submit_ticket_live_model(run_id, second["id"], waiting["id"])
        sender.assert_not_called()
        self.assertEqual(observer.ticket_live_approval(second["id"])["calls"], 0)
        self.runtime.ticket_live.settle(first["id"], pending["id"], {"inputTokens": 12, "outputTokens": 4})
        self.assertFalse(observer.ticket_live_progress()["hasUnsettledRequest"])
        self.runtime.submit_ticket_live_model(run_id, second["id"], waiting["id"])
        self.assertEqual(observer.ticket_live_approval(second["id"])["calls"], 1)

    def test_ticket_live_cannot_share_runtime_with_build_or_browser_runner(self):
        for keyword in ("build_runner", "browser_runner", "page_spec_browser_runner"):
            with self.subTest(keyword=keyword), self.assertRaisesRegex(ValueError, "不能与构建或浏览器模式"):
                runtime = TaskRuntime(":memory:", ticket_live_send=Mock(), **{keyword: Mock()})
                runtime.close()

    def test_ticket_live_rejects_unapproved_provider_or_model(self):
        for provider, model, message in (
                ("unsupported", "deepseek-flash", "仅支持"),
                ("deepseek", "deepseek-chat", "模型与供应商预设不匹配"),
                ("bailian", "", "必须指定模型")):
            with self.subTest(provider=provider, model=model), self.assertRaisesRegex(ValueError, message):
                self.runtime.create_ticket_live_approval(
                    self.run["id"], provider, model, 1, 50_000, list(TICKET_LIVE_SCOPE)
                )

    def test_ticket_live_approval_matches_the_configured_server_provider(self):
        runtime = TaskRuntime(":memory:", ticket_live_send=ticket_model_response,
                              ticket_live_provider="deepseek", ticket_live_model="deepseek-flash")
        self.addCleanup(runtime.close)
        document, mapping = ticket_inputs()
        project = runtime.create_project("固定供应商")
        contract = runtime.import_contract(project["id"], document, mapping)
        run = runtime.start_run(project["id"], contract["id"], "生成 B 分栏", "provider-binding", mode="fixed")
        run = runtime.submit_decision(run["id"], run["pendingDecision"]["id"], 1, "B")
        with self.assertRaisesRegex(RuntimeConflict, "服务端供应商预设"):
            runtime.create_ticket_live_approval(
                run["id"], "bailian", "qwen-plus", 1, 50_000, list(TICKET_LIVE_SCOPE)
            )

    def test_ticket_live_status_exposes_only_non_secret_configuration(self):
        status = self.runtime.ticket_live_progress()
        self.assertEqual(status["provider"], None)
        self.assertEqual(status["model"], None)
        self.assertTrue(status["requiresApproval"])
        self.assertFalse(status["hasUnsettledRequest"])

    def test_ticket_live_terminal_refusal_consumes_preview_without_sending(self):
        sender = Mock(side_effect=ticket_model_response)
        confirm = Mock(return_value=False)
        runtime = TaskRuntime(":memory:", ticket_live_send=sender, ticket_live_confirm=confirm)
        self.addCleanup(runtime.close)
        document, mapping = ticket_inputs()
        project = runtime.create_project("工单终端确认")
        contract = runtime.import_contract(project["id"], document, mapping)
        run = runtime.start_run(project["id"], contract["id"], "生成 B 分栏", "terminal-refusal", mode="fixed")
        run = runtime.submit_decision(run["id"], run["pendingDecision"]["id"], 1, "B")
        approval = runtime.create_ticket_live_approval(
            run["id"], "deepseek", "deepseek-flash", 1, 50_000, list(TICKET_LIVE_SCOPE)
        )
        preview = runtime.preview_ticket_live_model(run["id"], approval["id"], "把标题改为「值班工单」")
        with self.assertRaisesRegex(RuntimeConflict, "终端未批准"):
            runtime.submit_ticket_live_model(run["id"], approval["id"], preview["id"])
        sender.assert_not_called()
        confirm.assert_called_once()
        self.assertEqual(runtime.ticket_live_approval(approval["id"])["calls"], 0)
        with self.assertRaises(KeyError):
            runtime.submit_ticket_live_model(run["id"], approval["id"], preview["id"])

    def test_ticket_live_approval_and_request_are_bound_to_the_same_run(self):
        approval = self.approval()
        with self.assertRaisesRegex(RuntimeConflict, "审批与任务不匹配"):
            self.runtime.preview_ticket_live_model("other-run", approval["id"], "把标题改为「值班工单」")
        preview = self.runtime.preview_ticket_live_model(
            self.run["id"], approval["id"], "把标题改为「值班工单」"
        )
        with self.assertRaisesRegex(RuntimeConflict, "请求与任务不匹配"):
            self.runtime.submit_ticket_live_model("other-run", approval["id"], preview["id"])


if __name__ == "__main__":
    unittest.main()
