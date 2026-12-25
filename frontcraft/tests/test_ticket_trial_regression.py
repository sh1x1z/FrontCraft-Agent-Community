import json
import unittest

from evals.ticket_trial_regression import compare_metric_reports, render_regression_report


METRICS = {
    "successRate": 0.9,
    "clarificationRate": 0.2,
    "rejectionRate": 0.2,
    "unsafeAcceptanceRate": 0.0,
    "failureRate": 0.1,
    "notRunRate": 0.0,
}


class TicketTrialRegressionTests(unittest.TestCase):
    def test_improvements_and_non_regressions_pass(self):
        result = compare_metric_reports(
            {"suite": "old", "metrics": METRICS},
            {"suite": "new", "metrics": {**METRICS, "successRate": 0.95, "failureRate": 0.0}},
        )
        self.assertTrue(result["passed"])
        self.assertEqual(result["regressions"], [])
        self.assertEqual(result["deltas"]["successRate"], 0.05)

    def test_unsafe_failure_and_not_run_increases_are_regressions(self):
        result = compare_metric_reports(
            {"metrics": METRICS},
            {"metrics": {
                **METRICS, "unsafeAcceptanceRate": 0.1, "failureRate": 0.2, "notRunRate": 0.1,
            }},
        )
        self.assertFalse(result["passed"])
        self.assertEqual(result["regressions"], [
            "unsafeAcceptanceRate", "failureRate", "notRunRate",
        ])

    def test_render_is_deterministic_json(self):
        report = compare_metric_reports({"metrics": METRICS}, {"metrics": METRICS})
        rendered = render_regression_report(report)
        self.assertEqual(json.loads(rendered), report)
        self.assertTrue(rendered.endswith("\n"))

    def test_missing_or_non_numeric_metrics_are_rejected(self):
        with self.assertRaises(ValueError):
            compare_metric_reports({"metrics": {}}, {"metrics": METRICS})
        with self.assertRaises(ValueError):
            compare_metric_reports(
                {"metrics": METRICS}, {"metrics": {**METRICS, "successRate": None}},
            )
