"""Combination budgets use the existing ticket ledger, never a provider."""

import hashlib
import sqlite3
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from apps.api.__main__ import confirm_ticket_terminal
from engine.live_policy import UsageUnknown
from engine.provider_config import load_provider_config
from engine.provider_transport import provider_request_body
from engine.task_runtime import RuntimeConflict, TaskRuntime
from engine.trusted_ticket import ticket_inputs
from evals.ticket_generation_fixture import TicketGenerationFixture
from evals.ticket_combo_preflight import plan
from evals.ticket_retest_plan import retest_plan

from engine.design_agent import BudgetExceeded
from engine.ticket_live_policy import TicketBudget, TicketLiveLedger, TICKET_LIVE_SCOPE, ticket_preflight_estimate


class TicketBudgetTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.ledger = TicketLiveLedger(self.db, TicketBudget("smoke", 1, 20_000))

    def preview(self, budget=50_000):
        key = self.ledger.create("run", "deepseek", "deepseek-flash", 1, budget,
                                 list(TICKET_LIVE_SCOPE))["id"]
        request = self.ledger.preview(key, "run", None, "base", {})["id"]
        return key, request

    def test_preflight_reproduces_reviewed_bodies_without_granting_access(self):
        for provider, digest in (
            ("deepseek", "b0dbe4558395ca7ceb158b76013fc044de0134818859b768838a3879b3ab6a0d"),
            ("bailian", "b866e0334ff13565b2b4c1a3999447dc513b5b59ca52a1a2d086b8348ab75d6e"),
        ):
            report = plan(provider, "smoke", 1, 20_000)
            self.assertEqual(report["bodySha256"], digest)
            self.assertEqual(report["maxOutputTokens"], 256)
            self.assertFalse(report["realCallAllowed"])
            self.assertEqual(report["retries"], 0)

    def test_beijing_plus_rounds_up_and_preserves_shared_budget(self):
        report = plan("bailian", "full", 46, 1, model="qwen-plus")
        self.assertEqual(report["estimateMicroCny"], 7_066)
        self.assertEqual(report["cumulativeHoldMicroCny"], 2_300_000)
        self.assertEqual(report["bytes"], 2209)
        self.assertIsNone(report["blockedReason"])
        self.assertFalse(report["realCallAllowed"])
        self.assertEqual(TicketBudget("full", 46, report["estimateMicroCny"]).reserve, 18_432)
        self.assertEqual(plan("bailian", "full", 46, 20_000)["estimateMicroCny"], 20_000)
        other = load_provider_config({"FRONTCRAFT_PROVIDER": "bailian", "DASHSCOPE_REGION": "us-east-1",
                                      "DASHSCOPE_WORKSPACE_ID": "ws-fixture", "DASHSCOPE_MODEL": "qwen-plus"})
        with self.assertRaisesRegex(ValueError, "地域"):
            ticket_preflight_estimate(other, 50_000)

    def test_beijing_qwen4_cost_is_not_overridden_by_manual_estimate(self):
        for estimate in (1, 50_000):
            report = plan("bailian", "full", 46, estimate, model="qwen4-max")
            self.assertEqual(report["model"], "qwen4-max")
            self.assertEqual(report["region"], "cn-beijing")
            self.assertEqual(report["bodySha256"], "93b5c5197e7f82e950515cf311113a7ae48b44adecca84d9fc07359a191f16b6")
            self.assertEqual(report["bytes"], 2209)
            self.assertEqual(report["estimateMicroCny"], 89_600)
            self.assertEqual(report["maxInputTokens"], 8192)
            self.assertEqual(report["maxOutputTokens"], 256)
            self.assertEqual(report["cumulativeHoldMicroCny"], 2_300_000)
            self.assertEqual(report["blockedReason"], "estimate_exceeds_limit")
            self.assertFalse(report["realCallAllowed"])
        with self.assertRaises(ValueError):
            plan("deepseek", "full", 46, 50_000, model="qwen4-max")

    def test_qwen4_cannot_consume_an_attempt_by_skipping_cli_preflight(self):
        for budget in (None, TicketBudget("full", 1, 50_000)):
            ledger = TicketLiveLedger(self.db, budget)
            approval = ledger.create("run", "bailian", "qwen4-max", 1, 50_000, list(TICKET_LIVE_SCOPE))
            preview = ledger.preview(approval["id"], "run", None, "base", {})
            with self.assertRaisesRegex(BudgetExceeded, "qwen4-max"):
                ledger.reserve(approval["id"], preview["id"], "base")
            self.assertEqual(ledger.snapshot(approval["id"])["calls"], 0)
            self.assertFalse(ledger.has_unsettled_request())

    def test_frozen_retest_slots_leave_one_separate_smoke(self):
        report = retest_plan()
        self.assertFalse(report["realCallAllowed"])
        self.assertEqual(report["retries"], 0)
        self.assertEqual(report["target"], "https://api.deepseek.com/responses")
        self.assertEqual(report["sequenceSha256"], "672ef59c5407916d0511a34aed206436cfbf6497bcf88e861e7f26d1ba6a12e6")
        self.assertEqual([row["ordinal"] for row in report["turns"]], list(range(24, 46)))
        self.assertEqual(sum(row["holdMicroCny"] for row in report["turns"]), 1_100_000)
        self.assertEqual(plan("bailian", "full", 46, 50_000)["cumulativeHoldMicroCny"], 2_300_000)
        with self.assertRaises(ValueError):
            plan("deepseek", "full", 47, 50_000)

    def test_strict_positive_estimate_and_cumulative_ceiling(self):
        for estimate in (None, True, 0, -1, 50_001, 1.5):
            with self.assertRaises(ValueError):
                TicketBudget("smoke", 1, estimate)
        for stage, last in (("smoke", 1), ("round", 10), ("full", 46)):
            TicketBudget(stage, last, 50_000)
            for index in (0, True, last + 1):
                with self.assertRaises(ValueError):
                    TicketBudget(stage, index, 10_000)

    def test_local_estimate_is_checked_in_addition_to_existing_reserve(self):
        ids = self.preview(19_999)
        with self.assertRaises(BudgetExceeded):
            self.ledger.reserve(*ids, "base")
        self.assertEqual(self.ledger.snapshot(ids[0])["calls"], 0)
        self.assertEqual(self.ledger.request(*ids)["status"], "preview")

    def test_new_approval_cannot_reuse_same_attempt_even_after_settlement(self):
        ids = self.preview()
        self.ledger.reserve(*ids, "base")
        self.ledger.settle(*ids, {"inputTokens": 1, "outputTokens": 1})
        next_ids = self.preview()
        with self.assertRaises(BudgetExceeded):
            self.ledger.reserve(*next_ids, "base")
        next_round = TicketLiveLedger(self.db, TicketBudget("round", 2, 20_000))
        next_round.reserve(*next_ids, "base")
        self.assertEqual(next_round.snapshot(next_ids[0])["calls"], 1)


class TicketComboRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "combo.sqlite3"
        self.fixture = TicketGenerationFixture("deepseek")
        self.confirm = Mock(return_value=True)
        self.sender = Mock(wraps=self.fixture.send)
        self.runtime = self.open_runtime()
        project = self.runtime.create_project("组合预检")
        contract = self.runtime.import_contract(project["id"], *ticket_inputs())
        run = self.runtime.start_run(project["id"], contract["id"], "生成 B 分栏", "combo", mode="fixed")
        self.run_id = run["id"]
        self.runtime.submit_decision(self.run_id, run["pendingDecision"]["id"], 1, "B")

    def open_runtime(self, ordinal=1):
        runtime = TaskRuntime(self.path, ticket_budget=TicketBudget("round", ordinal, 20_000),
                              ticket_live_provider="deepseek", ticket_live_model="deepseek-flash",
                              ticket_live_send=self.sender, ticket_live_confirm=self.confirm)
        self.addCleanup(runtime.close)
        return runtime

    def preview(self, runtime, calls=1):
        approval = runtime.create_ticket_live_approval(
            self.run_id, "deepseek", "deepseek-flash", calls, 50_000, list(TICKET_LIVE_SCOPE))
        preview = runtime.preview_ticket_live_model(self.run_id, approval["id"], "把标题改为「晨班工单」")
        return self.run_id, approval["id"], preview["id"]

    def test_approval_and_preview_cover_estimate_above_historical_reserve(self):
        status = self.runtime.ticket_live_progress()
        self.assertEqual(status["reservedMicroCny"], 20_000)
        approval = self.runtime.create_ticket_live_approval(
            self.run_id, "deepseek", "deepseek-flash", 1, status["reservedMicroCny"], list(TICKET_LIVE_SCOPE))
        preview = self.runtime.preview_ticket_live_model(self.run_id, approval["id"], "把标题改为「晨班工单」")
        self.assertEqual(preview["reservedMicroCny"], 20_000)
        body = provider_request_body(preview["payload"], load_provider_config({"FRONTCRAFT_PROVIDER": "deepseek"}))
        self.assertEqual(hashlib.sha256(body).hexdigest(), plan("deepseek", "round", 1, 20_000)["bodySha256"])
        self.runtime.submit_ticket_live_model(self.run_id, approval["id"], preview["id"])
        self.sender.assert_called_once()

    def test_second_connection_settling_during_prompt_cannot_duplicate_dispatch(self):
        first = self.preview(self.runtime)
        other = self.open_runtime()
        second = self.preview(other)
        def settle_elsewhere(*_):
            self.confirm.side_effect = None
            other.submit_ticket_live_model(*second)
            return True
        self.confirm.side_effect = settle_elsewhere
        with self.assertRaisesRegex(BudgetExceeded, "序号"):
            self.runtime.submit_ticket_live_model(*first)
        self.sender.assert_called_once()
        self.assertEqual(self.runtime.ticket_live_approval(first[1])["calls"], 0)

    def test_unknown_usage_blocks_next_ordinal_before_confirmation(self):
        self.sender.side_effect = RuntimeError("unknown")
        with self.assertRaises(UsageUnknown):
            self.runtime.submit_ticket_live_model(*self.preview(self.runtime))
        other = self.open_runtime(2)
        with self.assertRaisesRegex(BudgetExceeded, "未结算"):
            other.submit_ticket_live_model(*self.preview(other))
        self.confirm.assert_called_once()
        self.sender.assert_called_once()

    def test_inexact_body_is_dismissed_before_prompt(self):
        self.assertEqual(self.runtime.ticket_live_progress()["maxCalls"], 1)
        with self.assertRaises(RuntimeConflict):
            self.preview(self.runtime, 2)
        ids = self.preview(self.runtime)
        self.confirm.side_effect = lambda payload, approval, row: confirm_ticket_terminal(
            payload, approval, row, self.fixture.config, budget=self.runtime.ticket_live.budget,
            expected="0" * 64)
        with patch("builtins.input") as prompt, patch("builtins.print"):
            with self.assertRaises(RuntimeConflict):
                self.runtime.submit_ticket_live_model(*ids)
        prompt.assert_not_called()
        self.sender.assert_not_called()

    def test_reviewed_body_still_requires_confirmation(self):
        ids = self.preview(self.runtime)
        self.runtime.submit_ticket_live_model(*ids)
        payload, approval, _ = self.confirm.call_args.args
        config = self.fixture.config
        digest = hashlib.sha256(provider_request_body(payload, config)).hexdigest()
        with patch("builtins.input", return_value="cancel") as prompt, patch("builtins.print"):
            self.assertFalse(confirm_ticket_terminal(
                payload, approval, {"expires_at": time.time() + 20}, config,
                budget=self.runtime.ticket_live.budget, expected=digest))
        prompt.assert_called_once()
