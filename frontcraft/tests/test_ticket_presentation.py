import unittest

from engine import natural_language_spec, ticket_presentation
from engine.trusted_ticket import ticket_spec


class TicketPresentationTests(unittest.TestCase):
    def test_normalizes_values_and_orders_paths(self):
        self.assertEqual(ticket_presentation.normalize_ticket_patch([
            {"path": "/page/reasonLabel", "value": "  后续行动  "},
            {"path": "/page/title", "value": "值班工单"},
        ]), {"title": "值班工单", "reasonLabel": "后续行动"})

    def test_only_exact_bounded_replacements_are_allowed(self):
        title = {"path": "/page/title", "value": "值班工单"}
        for patch in (
            [], None, {"page": {"title": "值班工单"}, "layout": "split"},
            [title, title], [{**title, "op": "replace"}], ["/page/title"],
            [{"path": [], "value": "值班工单"}],
            *[[{**title, "path": path}] for path in (
                "page.title", "/api/listPath", "/page/~1title", "/page/title/0", "/page/__proto__",
            )],
            *[[{**title, "value": value}] for value in (
                None, True, " ", "x" * 81, "\t甲", "甲\x7f", "甲\x85", "\ud800",
            )],
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                ticket_presentation.normalize_ticket_patch(patch)


    def test_applies_to_trusted_base_and_returns_only_actual_differences(self):
        base = ticket_spec()
        base["page"]["description"] = "上一版已确认说明"
        candidate = natural_language_spec.apply_ticket_patch(base, [
            {"path": "/page/title", "value": "值班工单"},
            {"path": "/page/description", "value": "上一版已确认说明"},
        ])
        self.assertEqual(candidate, {**base, "page": {**base["page"], "title": "值班工单"}})
        self.assertNotEqual(base["page"]["title"], "值班工单")
        self.assertEqual(natural_language_spec.ticket_copy_changes(base, candidate), [
            {"field": "title", "label": "标题", "before": base["page"]["title"], "after": "值班工单"},
        ])
        self.assertEqual(natural_language_spec.ticket_copy_changes(base, base), [])
        candidate["api"]["listPath"] = "/other"
        self.assertNotEqual(base["api"]["listPath"], "/other")
        with self.assertRaises(ValueError):
            natural_language_spec.ticket_copy_changes(base, candidate)
        with self.assertRaises(ValueError):
            natural_language_spec.apply_ticket_patch(candidate, [{"path": "/page/title", "value": "不可信"}])
