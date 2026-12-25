import json
import unittest
from pathlib import Path

from evals.ticket_model_evaluation import SEMANTIC_CASES_PATH, evaluate, CASES_PATH


class TicketModelSemanticEvaluationTests(unittest.TestCase):
    def test_extended_cases_are_separate_from_the_frozen_baseline(self):
        baseline = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        extended = json.loads(SEMANTIC_CASES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(baseline), 50)
        self.assertEqual(len(extended), 16)
        self.assertTrue(set(case["id"] for case in baseline).isdisjoint(case["id"] for case in extended))

    def test_extended_semantic_cases_pass_in_both_offline_modes(self):
        cases = json.loads(SEMANTIC_CASES_PATH.read_text(encoding="utf-8"))
        report = evaluate(cases)
        for mode in report["modes"].values():
            self.assertEqual(mode["cases"], {"passed": 16, "total": 16})
            self.assertEqual(mode["turns"], {"passed": 23, "total": 23})


if __name__ == "__main__":
    unittest.main()
