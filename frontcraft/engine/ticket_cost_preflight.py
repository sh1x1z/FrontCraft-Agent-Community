"""Offline evidence checks for a possible single ticket-model trial.

This module evaluates caller-provided evidence only. It never reads credentials,
queries a provider, or grants permission to perform a real request.
"""

from dataclasses import dataclass

from engine.live_policy import RESERVE


@dataclass(frozen=True)
class CostPreflight:
    status: str
    reason: str
    local_estimate_micro_cny: int
    provider_hard_cap_micro_cny: int | None = None
    real_call_allowed: bool = False


def check_cost_preflight(local_estimate_micro_cny=RESERVE, evidence=None):
    """Classify offline cost evidence; a pass is not a real-call approval."""
    if type(local_estimate_micro_cny) is not int or local_estimate_micro_cny < 0:
        raise ValueError("本地费用估值必须是非负整数微元")
    if evidence is None:
        return CostPreflight("blocked", "provider_hard_cap_unverified", local_estimate_micro_cny)
    if not isinstance(evidence, dict):
        raise ValueError("费用证据必须是对象")

    cap = evidence.get("hard_cap_micro_cny")
    if cap is None:
        if evidence.get("budget_warning_micro_cny") is not None:
            reason = "budget_warning_is_not_hard_cap"
        elif evidence.get("balance_micro_cny") is not None:
            reason = "balance_is_not_hard_cap"
        else:
            reason = "provider_hard_cap_unverified"
        return CostPreflight("blocked", reason, local_estimate_micro_cny)
    if type(cap) is not int or cap < 0:
        raise ValueError("供应商硬上限必须是非负整数微元")
    if evidence.get("currency") != "CNY" or evidence.get("scope") != "single_request":
        return CostPreflight("blocked", "hard_cap_scope_or_currency_unverified",
                             local_estimate_micro_cny, cap)
    if evidence.get("enforced") is not True:
        return CostPreflight("blocked", "hard_cap_enforcement_unverified",
                             local_estimate_micro_cny, cap)
    balance = evidence.get("balance_micro_cny")
    if balance is not None and (type(balance) is not int or balance < 0):
        raise ValueError("余额必须是非负整数微元")
    if balance is not None and balance < local_estimate_micro_cny:
        return CostPreflight("blocked", "known_balance_below_estimate",
                             local_estimate_micro_cny, cap)
    if cap < local_estimate_micro_cny:
        return CostPreflight("blocked", "hard_cap_below_local_estimate",
                             local_estimate_micro_cny, cap)
    return CostPreflight("passed", "offline_hard_cap_matches_estimate",
                         local_estimate_micro_cny, cap)
