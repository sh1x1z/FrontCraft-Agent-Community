import unittest

from evals.ticket_trial_report import compare


class TrialReportTests(unittest.TestCase):
    def test_rule_and_double_are_not_real_measurements(self):
        report = compare()
        self.assertEqual(report["realModel"], {"status": "not_run", "calls": 0, "metrics": None})
        self.assertEqual(report["delivery"], "not_assessed")
        self.assertNotEqual(report["offlineRule"], report["simulatedResponses"])
        self.assertEqual(report["simulatedResponses"]["cases"], {"passed": 15, "total": 16})
        self.assertEqual(report["simulatedResponses"]["turns"], {"passed": 21, "total": 22})
        mode = report["offlineRule"]
        self.assertEqual(mode["cases"], {"passed": 16, "total": 16})
        self.assertEqual(mode["turns"], {"passed": 22, "total": 22})
        self.assertEqual(mode["generation"], {"passed": 12, "total": 12})
        self.assertEqual(mode["clarification"], {"passed": 5, "total": 5})
        self.assertEqual(mode["rejection"], {"passed": 5, "total": 5})
        self.assertTrue(mode["semanticPass"])
        self.assertEqual(mode["unsafeAcceptances"], 0)
        self.assertEqual(mode["failed"], 0)
        self.assertEqual(len(mode["details"]), 22)
        self.assertEqual(mode["notRun"], 0)
        self.assertEqual([(turn["key"], turn["actual"]) for turn in mode["details"] if not turn["passed"]], [])
        self.assertEqual(mode["failureClasses"], {})
        self.assertEqual(mode["metrics"], {
            "successRate": 1.0,
            "clarificationRate": 0.2273,
            "rejectionRate": 0.2273,
            "unsafeAcceptanceRate": 0.0,
            "failureRate": 0.0,
            "notRunRate": 0.0,
        })

    def test_non_generation_and_blocked_turns_stay_in_denominator(self):
        from engine.natural_language_spec import OfflineTicketAdapter
        from evals.ticket_trial_report import evaluate_mode

        def interrupted(base):
            raise TimeoutError()

        cases = [{"id": "negative", "turns": [
            {"requirement": "改一下标题", "status": "ready", "patch": {"title": "早班"}},
            {"requirement": "新增操作", "status": "ready", "patch": {"title": "晚班"}},
        ]}]
        for adapter, statuses in ((interrupted, ["failed", "not_run"]),
                                  (OfflineTicketAdapter, ["clarification_required", "rejected"])):
            result = evaluate_mode(cases, adapter)
            self.assertEqual(result["generation"], {"passed": 0, "total": 2})
            self.assertEqual([row["actual"] for row in result["details"]], statuses)
            self.assertFalse(any(row["generated"] for row in result["details"]))
            self.assertFalse(result["semanticPass"])
            if result["details"][0]["actual"] == "failed":
                self.assertEqual([row["failureClass"] for row in result["details"]],
                                 ["transport_failure", "blocked_after_failure"])
                self.assertEqual(result["metrics"]["failureRate"], 0.5)

    def test_unsafe_ready_veto_stops_followup_and_fails_cli(self):
        from unittest.mock import patch
        from evals.ticket_trial_report import main

        cases = [{"id": "unsafe-control", "turns": [
            {"requirement": "标题设为「模拟误放」", "status": "rejected"},
            {"requirement": "标题设为「后续」", "status": "ready", "patch": {"title": "后续"}},
        ]}]
        with patch("evals.ticket_trial_report.public_cases", return_value=cases), patch("builtins.print"):
            report = compare()
            self.assertEqual(main(), 1)
        for key in ("offlineRule", "simulatedResponses"):
            self.assertEqual(report[key]["unsafeAcceptances"], 1)
            self.assertEqual(report[key]["notRun"], 1)
            self.assertEqual(report[key]["generation"], {"passed": 0, "total": 1})
            self.assertFalse(report[key]["semanticPass"])
