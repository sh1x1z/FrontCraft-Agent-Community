import unittest

from engine.ticket_change_review import summarize_ticket_changes


def change(field):
    return {"field": field, "label": field, "before": "旧", "after": "新"}


class TicketChangeReviewTests(unittest.TestCase):
    def test_copy_and_presentation_changes_have_separate_low_risk_labels(self):
        copy = summarize_ticket_changes([change("title")])
        display = summarize_ticket_changes([change("listDensity")])
        self.assertEqual((copy["risk"], copy["labels"]), ("low", ["copy-only"]))
        self.assertEqual((display["risk"], display["labels"]), ("low", ["presentation-only"]))

    def test_mixed_changes_are_explicitly_marked_for_review(self):
        result = summarize_ticket_changes([change("title"), change("reasonEmphasis")])
        self.assertEqual(result["risk"], "medium")
        self.assertEqual(result["labels"], ["copy-only", "presentation-only", "mixed"])
        self.assertEqual(result["changeCount"], 2)

    def test_unknown_fields_are_high_risk_but_never_authorized(self):
        result = summarize_ticket_changes([change("layout")])
        self.assertEqual(result["risk"], "high")
        self.assertIn("unknown-field", result["labels"])

    def test_empty_and_malformed_changes_are_rejected(self):
        self.assertIsNone(summarize_ticket_changes([]))
        with self.assertRaises(ValueError):
            summarize_ticket_changes([{"field": "title"}])
