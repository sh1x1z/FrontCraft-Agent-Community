import unittest
from dataclasses import replace
from unittest.mock import patch

from engine.provider_config import load_provider_config
from evals.provider_contract_evaluation import evaluate


class ProviderContractEvaluationTests(unittest.TestCase):
    def test_both_fixed_providers_pass_without_real_calls_or_key_leak(self):
        report = evaluate()

        self.assertTrue(report["passed"])
        self.assertEqual(report["realModel"], {"executed": False, "calls": 0})
        self.assertEqual([record["provider"] for record in report["records"]], ["deepseek", "bailian"])
        self.assertTrue(all(record["wireShapeExact"] for record in report["records"]))
        self.assertTrue(all(record["keyAbsentFromBody"] for record in report["records"]))

    def test_wrong_route_or_normalized_reply_cannot_pass_on_wire_keys_alone(self):
        for change in ({"base_url": "https://fixture.invalid"}, {"request_path": "/other"}):
            with self.subTest(change=change), patch(
                "evals.provider_contract_evaluation.load_provider_config",
                side_effect=lambda values: replace(load_provider_config(values), **change),
            ):
                self.assertFalse(evaluate()["passed"])
        with patch("engine.provider_transport._normalize_chat_reply", return_value={"status": "completed"}):
            self.assertFalse(evaluate()["passed"])


if __name__ == "__main__":
    unittest.main()
