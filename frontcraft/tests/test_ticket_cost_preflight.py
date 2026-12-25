import unittest

from engine.live_policy import RESERVE
from engine.ticket_cost_preflight import check_cost_preflight


class TicketCostPreflightTests(unittest.TestCase):
    def test_no_evidence_is_blocked_and_never_grants_real_permission(self):
        result = check_cost_preflight()
        self.assertEqual((result.status, result.reason), ("blocked", "provider_hard_cap_unverified"))
        self.assertFalse(result.real_call_allowed)
        self.assertEqual(result.local_estimate_micro_cny, RESERVE)

    def test_budget_warning_and_balance_are_not_hard_caps(self):
        for evidence, reason in (
            ({"budget_warning_micro_cny": RESERVE}, "budget_warning_is_not_hard_cap"),
            ({"balance_micro_cny": RESERVE * 2}, "balance_is_not_hard_cap"),
        ):
            with self.subTest(evidence=evidence):
                result = check_cost_preflight(evidence=evidence)
                self.assertEqual((result.status, result.reason), ("blocked", reason))
                self.assertIsNone(result.provider_hard_cap_micro_cny)
                self.assertFalse(result.real_call_allowed)

    def test_cap_must_be_single_request_cny_and_explicitly_enforced(self):
        base = {"hard_cap_micro_cny": RESERVE, "currency": "CNY",
                "scope": "single_request", "enforced": True}
        self.assertEqual(check_cost_preflight(evidence=base).status, "passed")
        for change, reason in (
            ({"currency": "USD"}, "hard_cap_scope_or_currency_unverified"),
            ({"scope": "account"}, "hard_cap_scope_or_currency_unverified"),
            ({"enforced": False}, "hard_cap_enforcement_unverified"),
        ):
            with self.subTest(change=change):
                evidence = {**base, **change}
                result = check_cost_preflight(evidence=evidence)
                self.assertEqual((result.status, result.reason), ("blocked", reason))

    def test_cap_and_known_balance_cannot_be_below_the_local_estimate(self):
        base = {"hard_cap_micro_cny": RESERVE, "currency": "CNY",
                "scope": "single_request", "enforced": True}
        self.assertEqual(check_cost_preflight(
            evidence={**base, "hard_cap_micro_cny": RESERVE - 1}).reason,
            "hard_cap_below_local_estimate")
        self.assertEqual(check_cost_preflight(
            evidence={**base, "balance_micro_cny": RESERVE - 1}).reason,
            "known_balance_below_estimate")

    def test_invalid_numeric_evidence_is_rejected(self):
        with self.assertRaises(ValueError):
            check_cost_preflight(evidence={"hard_cap_micro_cny": True})
        with self.assertRaises(ValueError):
            check_cost_preflight(evidence={"hard_cap_micro_cny": RESERVE,
                                           "currency": "CNY", "scope": "single_request",
                                           "enforced": True, "balance_micro_cny": -1})
