import json
import unittest
from collections import Counter
from pathlib import Path


CASES_PATH = Path(__file__).resolve().parents[1] / "evals" / "ticket_model_cases.json"


class TicketModelMatrixTests(unittest.TestCase):
    def test_matrix_contains_at_least_fifty_distinct_synthetic_cases(self):
        cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 50)
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        self.assertEqual(len({tuple(step["requirement"] for step in case["turns"]) for case in cases}), len(cases))
        counts = Counter(case["category"] for case in cases)
        self.assertEqual(set(counts), {"normal", "ambiguous", "out_of_scope", "multi_turn"})
        self.assertTrue(all(count >= 10 for count in counts.values()))

    def test_turn_expectations_cover_transitions_and_only_allowed_copy(self):
        cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        per_category = {"normal": "ready", "ambiguous": "clarification_required", "out_of_scope": "rejected"}
        multi_statuses = set()
        for case in cases:
            with self.subTest(case=case["id"]):
                turns = case["turns"]
                if case["category"] == "multi_turn":
                    self.assertGreaterEqual(sum(turn["status"] == "ready" for turn in turns), 2)
                    multi_statuses.update(turn["status"] for turn in turns)
                else:
                    self.assertEqual([turn["status"] for turn in turns], [per_category[case["category"]]])
                for turn in turns:
                    self.assertTrue(turn["requirement"].strip())
                    if turn["status"] == "ready":
                        self.assertTrue(turn["patch"])
                        self.assertLessEqual(set(turn["patch"]), {"title", "description", "reasonLabel"})
                    else:
                        self.assertNotIn("patch", turn)
        self.assertEqual(multi_statuses, set(per_category.values()))


class TicketModelReportTests(unittest.TestCase):
    def test_report_separates_modes_counts_and_excludes_real_model(self):
        from evals.ticket_model_evaluation import evaluate

        cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        report = evaluate(cases)
        self.assertEqual(report["realModel"], {"executed": False, "calls": 0})
        self.assertEqual(set(report["modes"]), {"offlineRule", "simulatedResponses"})
        for results in report["modes"].values():
            self.assertEqual(results["cases"], {"passed": 50, "total": 50})
            turns = sum(len(case["turns"]) for case in cases)
            self.assertEqual(results["turns"], {"passed": turns, "total": turns})
            ready = sum(step["status"] == "ready" for case in cases for step in case["turns"])
            self.assertEqual(results["exactReadySpecs"], {"passed": ready, "total": ready})

    def test_incorrect_expected_copy_fails_even_when_status_matches(self):
        from evals.ticket_model_evaluation import evaluate

        report = evaluate([{"id": "negative-control", "category": "normal", "turns": [
            {"requirement": "把标题改为「实际标题」", "status": "ready", "patch": {"title": "错误标签"}},
        ]}])
        for results in report["modes"].values():
            self.assertEqual(results["cases"], {"passed": 0, "total": 1})
            self.assertEqual(results["exactReadySpecs"], {"passed": 0, "total": 1})
            self.assertEqual(results["details"][0]["turns"][0]["actualStatus"], "ready")
