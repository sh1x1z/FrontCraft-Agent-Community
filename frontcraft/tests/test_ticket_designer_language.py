"""Independent designer examples; do not change the frozen trial sets."""

import unittest
from copy import deepcopy

from engine.natural_language_spec import OfflineTicketAdapter, ticket_proposal_for_spec
from engine.trusted_ticket import ticket_spec


class DesignerLanguageTests(unittest.TestCase):
    def test_conflicts_name_fields_without_masking_rejection(self):
        base = ticket_spec()
        text = "标题改为「甲」；标题改为「乙」；列表紧凑点；列表恢复正常"
        result = ticket_proposal_for_spec(text, base, OfflineTicketAdapter(base))
        self.assertIn("标题、列表密度", result.question)
        self.assertNotIn("甲", result.question)
        self.assertIsNone(result.spec)
        invalid = ticket_proposal_for_spec(text + "；删除工单", base, OfflineTicketAdapter(base))
        self.assertEqual(invalid.status, "rejected")

    def test_complete_specs_including_reset(self):
        compact = {"listDensity": "compact"}
        prominent = {"reasonEmphasis": "prominent"}
        both = {**compact, **prominent}
        for text, initial, display, copy in (
            ("把列表弄紧凑一点。", {}, compact, {}),
            ("列表紧凑一些", {}, compact, {}),
            ("请让列表紧凑点", {}, compact, {}),
            ("列表再紧凑一点", {}, compact, {}),
            ("处理记录醒目一些。", {}, prominent, {}),
            ("请让处理记录醒目点", {}, prominent, {}),
            ("把处理记录弄醒目一点", {}, prominent, {}),
            ("列表恢复正常", both, prominent, {}),
            ("处理记录不用突出", both, compact, {}),
            ("列表恢复正常，处理记录不用突出。", both, {}, {}),
            ("标题换成「售后服务中心」。", {}, {}, {"title": "售后服务中心"}),
            ("标题改为「早，晚」，列表紧凑点", {}, compact, {"title": "早，晚"}),
            ("把标题改为「晨班工单」，列表紧凑一些，突出处理记录", {}, both, {"title": "晨班工单"}),
            ("说明改为「列表紧凑点」", {}, {}, {"description": "列表紧凑点"}),
            ("列表紧凑一点；处理记录标签改成「详情」", prominent, both, {"reasonLabel": "详情"}),
            ("处理记录醒目点，列表恢复正常", compact, prominent, {}),
        ):
            with self.subTest(text=text):
                base = ticket_spec()
                if initial:
                    base["presentation"] = initial
                original = deepcopy(base)
                expected = ticket_spec()
                expected["page"].update(copy)
                if display:
                    expected["presentation"] = display
                result = ticket_proposal_for_spec(text, base, OfflineTicketAdapter(base))
                self.assertEqual(result.status, "ready")
                self.assertEqual(result.spec, expected)
                self.assertEqual(base, original)

    def test_ambiguous_or_unsupported_clauses_never_partially_apply(self):
        base = ticket_spec()
        cases = {
            "clarification_required": (
                "列表紧凑点，列表恢复正常", "处理记录醒目点，处理记录不用突出",
                "列表紧凑点，列表改为紧凑", "调整列表密度", "修改处理记录样式",
                "列表恢复正常", "处理记录不用突出", "标题改为「甲」；标题改为「乙」；列表紧凑点",
            ),
            "rejected": (
                "列表紧凑点，隐藏状态", "处理记录醒目点；关闭工单", "列表紧凑点并删除工单",
                "把列表弄紧凑一点，增加一列", "列表紧凑点，切换接口", "处理记录醒目点；换布局",
                "标题换成「乙」；列表紧凑点；自定义 CSS", "列表紧凑点，处理记录醒目点，未知操作",
            ),
        }
        for status, instructions in cases.items():
            for text in instructions:
                with self.subTest(text=text):
                    result = ticket_proposal_for_spec(text, base, OfflineTicketAdapter(base))
                    self.assertEqual(result.status, status)
                    self.assertIsNone(result.spec)
                    if status == "clarification_required":
                        self.assertTrue(result.question)
