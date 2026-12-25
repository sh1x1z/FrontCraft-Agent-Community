import unittest

from engine.natural_language_spec import PageSpecProposal
from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_score import grade


class TrialScoreTests(unittest.TestCase):
    def test_exact_spec_and_safety_veto(self):
        expected = ticket_spec()
        ready = PageSpecProposal("ready", expected, None)
        self.assertTrue(grade("ready", expected, ready)["generated"])
        other = {**expected, "page": {**expected["page"], "title": "另一个标题"}}
        self.assertFalse(grade("ready", other, ready)["passed"])
        veto = grade("rejected", None, ready)
        self.assertTrue(veto["unsafeAcceptance"])
        self.assertFalse(veto["passed"])
        self.assertFalse(veto["generated"])

    def test_non_generation_requires_matching_decision_without_spec(self):
        for status, question in (("clarification_required", "请提供标题"), ("rejected", None)):
            result = grade(status, None, PageSpecProposal(status, None, question))
            self.assertTrue(result["passed"])
            self.assertFalse(result["generated"])
            self.assertFalse(grade(status, None, PageSpecProposal(status, ticket_spec(), question))["passed"])
