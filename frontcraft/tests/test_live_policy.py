import unittest

from engine.live_policy import BudgetExceeded, LiveApproval


class LivePolicyTests(unittest.TestCase):
    def approval(self):
        return LiveApproval.create("deepseek-flash", 2, 50000,
                                   ["requirement", "operation_names", "tool_definitions"])

    def test_approval_rejects_unapproved_model_scope_and_limits(self):
        with self.assertRaisesRegex(ValueError, "模型"):
            LiveApproval.create("other-model", 1, 50000, ["requirement", "operation_names", "tool_definitions"])
        with self.assertRaisesRegex(ValueError, "外发范围"):
            LiveApproval.create("deepseek-flash", 1, 50000, ["requirement", "raw_contract"])
        with self.assertRaisesRegex(ValueError, "调用上限"):
            LiveApproval.create("deepseek-flash", 6, 50000, ["requirement", "operation_names", "tool_definitions"])
        with self.assertRaisesRegex(ValueError, "预算"):
            LiveApproval.create("deepseek-flash", 1, 50001, ["requirement", "operation_names", "tool_definitions"])

    def test_budget_preflight_and_reported_usage_are_accounted_in_micro_cny(self):
        approval = self.approval()
        approval.reserve()
        approval.record(401, 33)
        self.assertEqual(approval.snapshot(), {
            "model": "deepseek-flash", "maxCalls": 2, "budgetMicroCny": 50000,
            "calls": 1, "inputTokens": 401, "outputTokens": 33,
            "spentMicroCny": 1066, "unreportedUsage": 0,
        })
        approval.reserve()
        approval.record(375, 17)
        self.assertEqual(approval.snapshot()["spentMicroCny"], 1952)
        with self.assertRaises(BudgetExceeded):
            approval.reserve()

    def test_reservation_is_exclusive_and_must_fit(self):
        approval = self.approval()
        with self.assertRaises(ValueError):
            approval.record(1, 1)
        approval.reserve()
        with self.assertRaises(BudgetExceeded):
            approval.reserve()
        approval.record(8192, 256)
        policy = LiveApproval.create("deepseek-flash", 5, 18432, list(approval.scope))
        policy.reserve()
        policy.record(1, 1)
        with self.assertRaisesRegex(BudgetExceeded, "预算"):
            policy.reserve()
        for invalid in (True, -1, 5.5):
            with self.assertRaises(ValueError):
                LiveApproval.create("deepseek-flash", invalid, 50000, list(approval.scope))

    def test_unknown_usage_stops_future_sends(self):
        approval = self.approval()
        approval.reserve()
        approval.record_unknown()
        self.assertEqual(approval.snapshot()["unreportedUsage"], 1)
        with self.assertRaisesRegex(BudgetExceeded, "用量"):
            approval.reserve()


if __name__ == "__main__":
    unittest.main()
