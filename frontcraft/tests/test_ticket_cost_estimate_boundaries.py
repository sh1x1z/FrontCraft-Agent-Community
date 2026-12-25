import unittest

from evals.ticket_trial_review import approval_summary, estimate_request, fixed_request, review_control


class TicketCostEstimateBoundaryTests(unittest.TestCase):
    def test_assumed_token_scenarios_are_never_upper_bounds_or_permission(self):
        for assumed_tokens in (0, 1737, 10_000_000):
            with self.subTest(assumed_tokens=assumed_tokens):
                scenario = estimate_request(fixed_request(), assumed_input_tokens=assumed_tokens)
                self.assertEqual(scenario["estimatedMicroCny"], assumed_tokens * 2 + 256 * 8)
                self.assertEqual(scenario["inputTokenBasis"], "hypothetical_only")
                self.assertFalse(scenario["estimateIsUpperBound"])
                decision = approval_summary({
                    "scope": "single_request", "microCny": scenario["estimatedMicroCny"],
                    "enforced": True,
                })
                self.assertFalse(decision["realCallAllowed"])
                self.assertNotEqual(decision["costStatus"], "passed")

    def test_missing_token_bound_blocks_even_a_large_single_request_cap(self):
        decision = approval_summary({
            "scope": "single_request", "microCny": 10**12, "enforced": True,
        })
        self.assertEqual(decision["costReason"], "single_request_cap_claim_unverified")
        self.assertFalse(decision["realCallAllowed"])

    def test_cumulative_and_warning_controls_remain_distinct(self):
        cumulative = review_control({"scope": "cumulative", "microCny": 10**12, "enforced": True}, None)
        warning = review_control({"scope": "warning", "microCny": 10**12, "enforced": False}, None)
        self.assertEqual(cumulative.reason, "cumulative_limit_not_single_request")
        self.assertEqual(warning.reason, "budget_warning_is_not_hard_cap")
        self.assertFalse(cumulative.real_call_allowed)
        self.assertFalse(warning.real_call_allowed)


if __name__ == "__main__":
    unittest.main()
