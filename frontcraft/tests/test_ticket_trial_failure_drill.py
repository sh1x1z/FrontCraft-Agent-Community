import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from engine.design_agent import BudgetExceeded
from engine.live_policy import UsageUnknown
from engine.task_runtime import TaskRuntime
from engine.ticket_model import OfflineTicketApproval, TicketModelConflict, ticket_model_response
from engine.trusted_ticket import ticket_inputs
from evals.ticket_trial_manifest import manifest


class TrialFailureTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "trial.sqlite3"
        self.runtime = TaskRuntime(self.db)
        self.addCleanup(lambda: self.runtime.close())
        self.row = manifest()[0]
        self.instruction = json.loads(self.row["payload"]["input"])["instruction"]

    def new_run(self):
        project = self.runtime.create_project("工单演练")["id"]
        contract = self.runtime.import_contract(project, *ticket_inputs())
        run = self.runtime.start_run(project, contract["id"], "生成 B 分栏", "trial", mode="fixed")
        decision = run["pendingDecision"]
        self.runtime.submit_decision(run["id"], decision["id"], decision["version"], "B")
        return project, run["id"]

    def test_approval_pins_one_exact_simulated_request(self):
        _, run = self.new_run()
        preview = self.runtime.preview_ticket_model(run, self.instruction)
        row = self.runtime.ticket_models.request(run, preview["id"])
        approval = OfflineTicketApproval.review(preview)
        self.assertEqual(approval.request_sha256, self.row["requestSha256"])
        self.assertEqual(approval.model, self.row["payload"]["model"])
        approval.require_match(row)
        for changes in ({"request_id": "other"}, {"run_id": "other"}, {"base_id": "other"},
                        {"source_hash": "other"}, {"model": "other"}, {"request_sha256": "0" * 64},
                        {"expires_at": preview["expiresAt"] + 1}, {"calls": 0}, {"calls": 2},
                        {"calls": True}, {"calls": 1.0}):
            with self.subTest(changes=changes), self.assertRaises(TicketModelConflict):
                replace(approval, **changes).require_match(row)
        with self.assertRaises(TicketModelConflict):
            OfflineTicketApproval.review({**preview, "mode": "live"})
        with self.assertRaises(TicketModelConflict):
            OfflineTicketApproval.review({**preview, "payload": {**preview["payload"], "model": "other"}})
        preview["payload"]["input"] += " "
        with self.assertRaises(TicketModelConflict):
            approval.require_match({**row, "payload_json": json.dumps(preview["payload"])})
        with patch("engine.ticket_model.time") as clock:
            clock.time.return_value = preview["expiresAt"]
            with self.assertRaises(TicketModelConflict):
                approval.require_match(row)
            with self.assertRaises(TicketModelConflict):
                OfflineTicketApproval.review(preview)

    def test_wrong_run_and_expiry_never_consume_the_fixed_request(self):
        project, run = self.new_run()
        _, other = self.new_run()
        preview = self.runtime.preview_ticket_model(run, self.instruction)
        self.assertEqual(preview["payload"], self.row["payload"])
        self.assertEqual(preview["sourceHash"], self.row["baseSha256"])
        with patch("engine.task_runtime.ticket_model_response") as send:
            with self.assertRaises(KeyError):
                self.runtime.submit_ticket_model(other, preview["id"])
            with patch("engine.ticket_model.time") as clock:
                clock.time.return_value = preview["expiresAt"]
                with self.assertRaises(TicketModelConflict):
                    self.runtime.submit_ticket_model(run, preview["id"])
            send.assert_not_called()
        self.assertEqual(self.runtime.page_spec_versions(project), [])

    def test_cancel_replaces_preview_and_two_consumers_leave_one_attempt(self):
        project, run = self.new_run()
        first = self.runtime.preview_ticket_model(run, self.instruction)
        self.assertEqual(self.runtime.dismiss_ticket_model(run, first["id"]), {"dismissed": True})
        with self.assertRaises(KeyError):
            self.runtime.ticket_models.request(run, first["id"])
        second = self.runtime.preview_ticket_model(run, self.instruction)
        self.assertNotEqual(first["id"], second["id"])
        other = TaskRuntime(self.db)
        self.addCleanup(other.close)
        replies = []
        with patch("engine.task_runtime.ticket_model_response", side_effect=lambda payload: ticket_model_response(payload)):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(runtime.submit_ticket_model, run, second["id"])
                           for runtime in (self.runtime, other)]
                for future in futures:
                    try:
                        replies.append(("ok", future.result()))
                    except Exception as error:
                        replies.append(("error", type(error), str(error)))
        self.assertEqual([item[0] for item in replies].count("ok"), 1, replies)
        self.assertEqual([item[1] for item in replies if item[0] == "error"], [TicketModelConflict])
        attempts = self.runtime.connection.execute(
            "SELECT COUNT(*) FROM ticket_model_attempts WHERE request_id = ?", (second["id"],)
        ).fetchone()[0]
        self.assertEqual(attempts, 1)
        self.assertEqual(self.runtime.page_spec_versions(project), [])

    def test_interruption_or_missing_usage_blocks_even_after_restart(self):
        for reply in (TimeoutError(), {"status": "completed"}):
            project, run = self.new_run()
            preview = self.runtime.preview_ticket_model(run, self.instruction)
            with patch("engine.task_runtime.ticket_model_response", side_effect=[reply]) as send:
                with self.assertRaises(UsageUnknown):
                    self.runtime.submit_ticket_model(run, preview["id"])
                self.runtime.close()
                self.runtime = TaskRuntime(self.db)
                with self.assertRaises(TicketModelConflict):
                    self.runtime.submit_ticket_model(run, preview["id"])
                fresh = self.runtime.preview_ticket_model(run, self.instruction)
                with self.assertRaises(BudgetExceeded):
                    self.runtime.submit_ticket_model(run, fresh["id"])
                send.assert_called_once_with(self.row["payload"])
            self.assertEqual(self.runtime.page_spec_versions(project), [])

    def test_invalid_result_and_exhausted_quota_are_closed_without_retry(self):
        project, run = self.new_run()
        with patch("engine.task_runtime.ticket_model_response", return_value="not-an-object") as send:
            preview = self.runtime.preview_ticket_model(run, self.instruction)
            with self.assertRaises(UsageUnknown):
                self.runtime.submit_ticket_model(run, preview["id"])
            self.assertEqual(send.call_count, 1)
        fresh = self.runtime.preview_ticket_model(run, self.instruction)
        with patch("engine.task_runtime.ticket_model_response", side_effect=ticket_model_response) as send:
            with self.assertRaises(BudgetExceeded):
                self.runtime.submit_ticket_model(run, fresh["id"])
            send.assert_not_called()

        project, run = self.new_run()
        for _ in range(5):
            preview = self.runtime.preview_ticket_model(run, self.instruction)
            self.runtime.submit_ticket_model(run, preview["id"])
        preview = self.runtime.preview_ticket_model(run, self.instruction)
        with patch("engine.task_runtime.ticket_model_response", side_effect=ticket_model_response) as send:
            with self.assertRaises(BudgetExceeded):
                self.runtime.submit_ticket_model(run, preview["id"])
            send.assert_not_called()
        self.assertEqual(self.runtime.page_spec_versions(project), [])
