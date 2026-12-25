import json
import unittest
from collections import Counter

from engine.natural_language_spec import validate_ticket_page_spec
from engine.trusted_ticket import ticket_spec
from evals.ticket_model_evaluation import CASES_PATH


class TrialCaseTests(unittest.TestCase):
    def test_public_set_is_distinct_and_has_independent_expected_specs(self):
        old = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        known = {t["requirement"] for case in old for t in case["turns"]}
        cases = json.loads(CASES_PATH.with_name("ticket_trial_cases.json").read_text(encoding="utf-8"))
        expected = {"rewrite": "ready", "ambiguous": "clarification_required", "out_of_scope": "rejected"}
        self.assertEqual(Counter(case["category"] for case in cases), {k: 4 for k in [*expected, "multi_turn"]})
        self.assertEqual(len({case["id"] for case in cases}), 16)
        for case in cases:
            base = ticket_spec()
            turns = case["turns"]
            if case["category"] in expected:
                self.assertEqual([t["status"] for t in turns], [expected[case["category"]]])
            else:
                self.assertGreaterEqual(sum(t["status"] == "ready" for t in turns), 2)
            for turn in turns:
                self.assertNotIn(turn["requirement"], known)
                known.add(turn["requirement"])
                if turn["status"] == "ready":
                    updated = {**base, "page": {**base["page"], **turn["patch"]}}
                    self.assertNotEqual(base, updated)
                    self.assertTrue(validate_ticket_page_spec(updated))
                    base = updated
                else:
                    self.assertIn(turn["status"], ("rejected", "clarification_required"))
                    self.assertNotIn("patch", turn)
