import unittest

from evals.ticket_display_evaluation import compare


class TicketDisplayEvaluationTests(unittest.TestCase):
    def test_separate_development_results_do_not_claim_real_model_coverage(self):
        report = compare()
        for mode in ("offlineRule", "simulatedResponses"):
            self.assertEqual(report[mode]["cases"], {"passed": 5, "total": 5})
            self.assertEqual(report[mode]["turns"], {"passed": 11, "total": 11})
        self.assertEqual(report["realModel"], {"status": "not_run", "calls": 0})
