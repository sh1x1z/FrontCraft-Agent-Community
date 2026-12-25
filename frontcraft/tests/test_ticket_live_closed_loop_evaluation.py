import unittest
from unittest.mock import patch

from engine.task_runtime import TaskRuntime
from evals.ticket_live_closed_loop_evaluation import evaluate


class TicketLiveClosedLoopEvaluationTests(unittest.TestCase):
    def test_closed_states_remain_blocked_without_real_calls(self):
        report = evaluate()

        self.assertTrue(report["passed"])
        self.assertEqual(report["realModel"], {"executed": False, "calls": 0})
        self.assertEqual([case["name"] for case in report["cases"]],
                         ["terminal_refusal", "unknown_usage", "budget_exhausted"])
        self.assertTrue(all(case["passed"] for case in report["cases"]))

    def test_silent_second_submit_is_not_evidence_of_a_block(self):
        submit = TaskRuntime.submit_ticket_live_model

        def silent_after_first(runtime, run_id, approval_id, request_id):
            if runtime.ticket_live_approval(approval_id)["calls"]:
                return None
            return submit(runtime, run_id, approval_id, request_id)

        with patch.object(TaskRuntime, "submit_ticket_live_model", silent_after_first):
            report = evaluate()
        self.assertFalse(report["passed"])
        self.assertEqual([case["name"] for case in report["cases"] if not case["passed"]],
                         ["unknown_usage", "budget_exhausted"])


if __name__ == "__main__":
    unittest.main()
