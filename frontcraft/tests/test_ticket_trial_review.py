import io
import json
import unittest
from datetime import date
from unittest.mock import Mock, patch

from engine.deepseek import send_once
from evals.ticket_trial_review import (
    acknowledge_offline_review, approval_summary, estimate_request, fixed_request,
    request_differences, review_control,
    review_cap_evidence, validate_cap_evidence_shape,
)


class ControlReviewTests(unittest.TestCase):
    def test_single_request_cap_evidence_uses_a_closed_redacted_envelope(self):
        evidence = {
            "source": "provider_console", "verifiedAt": "2026-12-23",
            "model": "deepseek-flash", "currency": "CNY", "scope": "single_request",
            "enforced": True, "hardCapMicroCny": 6000, "appliesTo": "responses_api",
        }
        self.assertEqual(validate_cap_evidence_shape(evidence), evidence)
        for mutation in (
            {"account": "private"}, {"screenshot": "private"}, {"key": "secret"},
            {"rawText": "private"}, {"source": ""}, {"verifiedAt": "x" * 81},
            {"hardCapMicroCny": True}, {"hardCapMicroCny": 0}, {"enforced": 1},
        ):
            with self.subTest(mutation=mutation):
                with self.assertRaises(ValueError) as caught:
                    validate_cap_evidence_shape({**evidence, **mutation})
                self.assertNotIn("private", str(caught.exception))
                self.assertNotIn("secret", str(caught.exception))

    def test_cap_evidence_claims_must_match_request_and_stay_unverified(self):
        evidence = {
            "source": "provider_console", "verifiedAt": date.today().isoformat(),
            "model": "deepseek-flash", "currency": "CNY", "scope": "single_request",
            "enforced": True, "hardCapMicroCny": 6000, "appliesTo": "responses_api",
        }
        result = review_cap_evidence(evidence)
        self.assertEqual(result, {
            "status": "blocked", "reason": "evidence_source_not_independently_verified",
            "realCallAllowed": False,
        })
        for change, reason in (
            ({"verifiedAt": "not-a-date"}, "verification_date_invalid"),
            ({"verifiedAt": "20260101"}, "verification_date_invalid"),
            ({"verifiedAt": "9999-12-31"}, "verification_date_in_future"),
            ({"source": "private"}, "evidence_source_unrecognized"),
            ({"model": "other-model"}, "evidence_model_mismatch"),
            ({"currency": "USD"}, "evidence_currency_mismatch"),
            ({"scope": "cumulative"}, "evidence_scope_not_single_request"),
            ({"appliesTo": "other_api"}, "evidence_api_mismatch"),
            ({"enforced": False}, "evidence_enforcement_not_claimed"),
        ):
            with self.subTest(change=change):
                self.assertEqual(review_cap_evidence({**evidence, **change})["reason"], reason)

    def test_claim_does_not_override_cumulative_or_warning_control(self):
        claim = {
            "source": "official_documentation", "verifiedAt": date.today().isoformat(),
            "model": "deepseek-flash", "currency": "CNY", "scope": "single_request",
            "enforced": True, "hardCapMicroCny": 6000, "appliesTo": "responses_api",
        }
        for scope, reason in (("cumulative", "cumulative_limit_not_single_request"),
                              ("warning", "budget_warning_is_not_hard_cap")):
            control = {"scope": scope, "microCny": 5000000, "enforced": True}
            summary = approval_summary(control, evidence=claim)
            self.assertEqual(summary["costReason"], reason)
            self.assertEqual(summary["evidenceReview"]["reason"], "evidence_source_not_independently_verified")
            self.assertIsNone(summary["singleRequestCapMicroCny"])
            self.assertFalse(summary["realCallAllowed"])
        self.assertNotIn("private", str(approval_summary(evidence={**claim, "source": "private"})))

    def test_only_an_enforced_single_request_cap_can_pass_offline(self):
        for scope, enforced, reason in (
            ("warning", True, "budget_warning_is_not_hard_cap"),
            ("cumulative", True, "cumulative_limit_not_single_request"),
            ("single_request", False, "single_request_cap_not_enforced"),
            ("single_request", True, "single_request_cap_claim_unverified"),
        ):
            result = review_control({"scope": scope, "microCny": 100, "enforced": enforced}, 100)
            self.assertEqual(result.status, "blocked")
            self.assertEqual(result.reason, reason)
            self.assertFalse(result.real_call_allowed)
        self.assertEqual(review_control(None, 100).status, "blocked")

    def test_warning_cumulative_and_operator_claim_never_become_single_request_cap(self):
        controls = (
            {"scope": "warning", "microCny": 5, "enforced": True},
            {"scope": "cumulative", "microCny": 5, "enforced": True},
            {"scope": "single_request", "microCny": 5, "enforced": True},
        )
        for control in controls:
            with self.subTest(scope=control["scope"]):
                result = review_control(control, 1)
                self.assertEqual(result.status, "blocked")
                self.assertFalse(result.real_call_allowed)
                self.assertNotEqual(result.reason, "offline_hard_cap_matches_estimate")
                if control["scope"] != "single_request":
                    self.assertIsNone(result.provider_hard_cap_micro_cny)

    def test_cumulative_and_warning_controls_cannot_be_combined_into_a_single_cap(self):
        for control in (
            {"scope": "cumulative", "microCny": 5, "enforced": True},
            {"scope": "warning", "microCny": 5, "enforced": True},
            {"scope": "single_request", "microCny": 5, "enforced": True},
        ):
            with self.subTest(scope=control["scope"]):
                result = review_control(control, None)
                self.assertEqual(result.status, "blocked")
                self.assertFalse(result.real_call_allowed)
                self.assertNotEqual(result.reason, "offline_hard_cap_matches_estimate")

    def test_closed_schema_does_not_echo_extra_values(self):
        control = {"scope": "single_request", "microCny": 100, "enforced": True}
        for change in ({"account": "private"}, {"balance": 3}, {"scope": "private"},
                       {"microCny": True}, {"microCny": -1}, {"enforced": 1}):
            with self.assertRaises(ValueError) as caught:
                review_control({**control, **change}, 100)
            self.assertNotIn("private", str(caught.exception))


class RequestReviewTests(unittest.TestCase):
    def test_confirmation_rebuilds_the_whole_request_lock_and_rejects_drift(self):
        summary = approval_summary()
        lock = summary["requestLock"]
        for change in ({"recipient": "other"}, {"model": "other"}, {"maxCalls": 2},
                       {"maxCalls": True}, {"retries": False}, {"retries": 1},
                       {"bodySha256": "0" * 64}):
            changed = {**lock, **change}
            result = acknowledge_offline_review({**summary, "requestLock": changed}, changed["bodySha256"])
            self.assertEqual(result["status"], "blocked", change)
        for change in ({"requestSha256": "0" * 64}, {"realCallAllowed": True},
                       {"costStatus": "passed"}, {"method": "GET"}, {"requestLock": None}):
            result = acknowledge_offline_review({**summary, **change}, summary["requestSha256"])
            self.assertEqual(result["status"], "blocked", change)

    def test_terminal_confirmation_only_previews_the_fixed_body_and_never_sends(self):
        from evals.ticket_trial_review import main
        for answer, code in ((approval_summary()["requestSha256"], 0), ("private", 1), (EOFError(), 1)):
            with patch("builtins.input", side_effect=[answer]), patch("sys.stdout", new_callable=io.StringIO) as output, \
                    patch("engine.deepseek.send_once") as send:
                self.assertEqual(main(["--confirm-offline"]), code)
                send.assert_not_called()
                lines = output.getvalue().splitlines()
                self.assertEqual(json.loads(lines[-2]), fixed_request())
                result = json.loads(lines[-1])
                self.assertEqual(result["status"], "blocked" if code else "offline_review_acknowledged")
                self.assertFalse(result["realCallAllowed"])
                self.assertNotIn("private", output.getvalue())

    def test_offline_hash_confirmation_cannot_authorize_a_request(self):
        summary = approval_summary()
        request_sha256 = summary["requestSha256"]
        self.assertEqual(acknowledge_offline_review(summary, request_sha256), {
            "status": "offline_review_acknowledged", "requestSha256": request_sha256,
            "realCallAllowed": False,
        })
        for invalid_summary, typed_hash in (
            (summary, "0" * 64), ({**summary, "requestLock": {"matchesFixedRequest": False,
             "bodySha256": request_sha256}}, request_sha256), (None, request_sha256),
        ):
            with self.subTest(typed_hash=typed_hash):
                result = acknowledge_offline_review(invalid_summary, typed_hash)
                self.assertEqual(result["status"], "blocked")
                self.assertFalse(result["realCallAllowed"])

    def test_fixed_body_and_transport_match_application(self):
        payload = fixed_request()
        self.assertEqual(request_differences(payload), [])
        connection = Mock()
        connection.getresponse.return_value = Mock(status=200, read=Mock(return_value=b"{}"))
        factory = Mock(return_value=connection)
        send_once("fixture", payload, factory)
        factory.assert_called_once_with("api.deepseek.com", timeout=30)
        self.assertEqual(connection.request.call_args.args, ("POST", "/responses"))
        self.assertEqual(len(connection.request.call_args.kwargs["body"]), 1737)

    def test_extra_context_and_model_drift_are_not_approved(self):
        payload = fixed_request()
        for key in ("pendingField", "currentDisplay", "history", "contract", "response", "code"):
            changed = json.dumps({**json.loads(payload["input"]), key: "private"})
            self.assertEqual(request_differences({**payload, "input": changed}), ["input_fields", "body_sha256"])
        self.assertEqual(request_differences({**payload, "model": "other"}), ["model", "body_sha256"])
        self.assertEqual(request_differences({**payload, "store": True}), ["body_sha256"])


    def test_body_bytes_are_not_converted_into_input_tokens(self):
        payload = fixed_request()
        self.assertEqual(estimate_request(payload), {
            "bodyBytes": 1737, "assumedInputTokens": None,
            "estimatedMicroCny": None, "maxOutputTokens": 256,
            "inputTokenBasis": "unknown", "estimateIsUpperBound": False,
            "tariffDate": "2026-12-22",
        })
        scenario = estimate_request(payload, assumed_input_tokens=1737)
        self.assertEqual(scenario["estimatedMicroCny"], 5522)
        self.assertEqual(scenario["inputTokenBasis"], "hypothetical_only")
        self.assertFalse(scenario["estimateIsUpperBound"])
        with self.assertRaises(ValueError):
            estimate_request({**payload, "max_output_tokens": 257})
        for assumed in (True, -1, 1.5):
            with self.assertRaises(ValueError):
                estimate_request(payload, assumed_input_tokens=assumed)

    def test_token_scenario_never_proves_single_request_cap_is_sufficient(self):
        control = {"scope": "single_request", "microCny": 6000, "enforced": True}
        self.assertEqual(approval_summary(control)["costReason"], "single_request_cap_claim_unverified")
        self.assertFalse(approval_summary(control)["realCallAllowed"])

    def test_no_second_attempt_or_redirect_after_unknown_result(self):
        for failure in (TimeoutError(), Mock(status=307), Mock(status=503),
                        Mock(status=200, read=Mock(return_value=b"invalid"))):
            with self.subTest(failure=failure):
                connection = Mock()
                connection.getresponse.side_effect = [failure]
                factory = Mock(return_value=connection)
                with self.assertRaises(RuntimeError):
                    send_once("fixture", fixed_request(), factory)
                factory.assert_called_once()
                connection.request.assert_called_once()
                connection.close.assert_called_once_with()

    def test_review_pins_scope_and_is_never_authorization(self):
        summary = approval_summary()
        self.assertEqual(summary["reviewType"], "offline_preflight_only")
        self.assertEqual(summary["recipient"], "https://api.deepseek.com/responses")
        self.assertEqual(summary["requestSha256"], "3f106558c5cd6daf21aa956374a811e69ba6e20e4b7de9bf954eca45b4a76e00")
        self.assertEqual(summary["model"], "deepseek-flash")
        self.assertEqual((summary["maxCalls"], summary["maxOutputTokens"], summary["retries"]), (1, 256, 0))
        self.assertEqual(summary["requestLock"], {
            "recipient": "https://api.deepseek.com/responses", "model": "deepseek-flash",
            "bodySha256": "3f106558c5cd6daf21aa956374a811e69ba6e20e4b7de9bf954eca45b4a76e00",
            "maxCalls": 1, "retries": 0, "matchesFixedRequest": True,
        })
        self.assertIsNone(summary["singleRequestCapMicroCny"])
        self.assertEqual(summary["costStatus"], "blocked")
        self.assertFalse(summary["evidenceSourceVerified"])
        self.assertFalse(summary["credentialsRead"])
        self.assertFalse(summary["requestSent"])
        self.assertTrue(summary["approvalRequired"])
        self.assertFalse(summary["realCallAllowed"])
        self.assertNotIn("晨班工单", str(summary))
        matched = approval_summary({"scope": "single_request", "microCny": 6000, "enforced": True})
        self.assertEqual(matched["costStatus"], "blocked")
        self.assertEqual(matched["costReason"], "single_request_cap_claim_unverified")
        self.assertFalse(matched["realCallAllowed"])

    def test_cumulative_rejection_does_not_bound_the_crossing_request(self):
        for amount in (1, 5522, 10_000_000):
            summary = approval_summary({"scope": "cumulative", "microCny": amount, "enforced": True})
            self.assertEqual(summary["costReason"], "cumulative_limit_not_single_request")
            self.assertEqual(summary["costStatus"], "blocked")
            self.assertIsNone(summary["singleRequestCapMicroCny"])
            self.assertFalse(summary["realCallAllowed"])
