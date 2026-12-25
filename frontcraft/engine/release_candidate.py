"""Offline release-candidate state classification.

The classifier consumes explicit local evidence only. It never checks a
provider, reads credentials, or grants permission for a real model call.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ReleaseCandidateAssessment:
    """Independent states prevent offline readiness from implying release."""

    statuses: tuple[str, ...]
    overall: str
    reasons: tuple[str, ...]


def assess_release_candidate(evidence: dict) -> ReleaseCandidateAssessment:
    """Classify offline readiness, real-call blocking and release blocking."""
    if not isinstance(evidence, dict):
        raise ValueError("RC 证据必须是对象")
    required = {
        "offline_tests_passed",
        "clean_checkout_passed",
        "provider_cap_verified",
        "real_call_approved",
        "public_evaluation_passed",
        "formal_release_approved",
    }
    if set(evidence) != required or any(type(evidence[key]) is not bool for key in required):
        raise ValueError("RC 证据字段必须完整且全部为布尔值")

    reasons = []
    offline_ready = evidence["offline_tests_passed"] and evidence["clean_checkout_passed"]
    if not offline_ready:
        reasons.append("offline_evidence_incomplete")

    real_call_blocked = not (
        evidence["provider_cap_verified"] and evidence["real_call_approved"]
    )
    if not evidence["provider_cap_verified"]:
        reasons.append("provider_cap_unverified")
    if not evidence["real_call_approved"]:
        reasons.append("real_call_not_approved")

    release_blocked = not (
        offline_ready
        and evidence["public_evaluation_passed"]
        and evidence["formal_release_approved"]
        and not real_call_blocked
    )
    if not evidence["public_evaluation_passed"]:
        reasons.append("public_evaluation_incomplete")
    if not evidence["formal_release_approved"]:
        reasons.append("formal_release_not_approved")

    statuses = []
    if offline_ready:
        statuses.append("offline-ready")
    if real_call_blocked:
        statuses.append("real-call-blocked")
    if release_blocked:
        statuses.append("release-blocked")
    if not release_blocked and not real_call_blocked:
        statuses = ["go"]
    return ReleaseCandidateAssessment(
        statuses=tuple(statuses),
        overall="GO" if statuses == ["go"] else "NO-GO",
        reasons=tuple(dict.fromkeys(reasons)),
    )
