import json
import unittest

from engine.natural_language_spec import OfflineTicketAdapter, ticket_proposal_for_spec
from engine.trusted_ticket import ticket_spec
from evals.ticket_model_evaluation import CASES_PATH
from evals.ticket_trial_manifest import digest, manifest, public_cases


class TicketCopyIntentTests(unittest.TestCase):
    def test_frozen_public_cases_and_requests(self):
        legacy_cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(digest(legacy_cases),
                         "c70cbc46fdcc4b64a6b2648f46522b8e696b68c145fa28c692037155bb24d0bb")
        self.assertEqual(digest(public_cases()),
                         "05d0df59231d5aefc10b79dd66b6bf3186029b0a262243660081b988e9ea5fe2")
        self.assertEqual(digest(manifest()),
                         "a0d21b4005a099fbf36b97db8b26ceaa785fd24785cad5dd0480aef9be603fa6")

    def test_frozen_public_results_remain_separate_and_do_not_regress(self):
        from evals.ticket_trial_report import compare

        report = compare()
        local = report["offlineRule"]
        self.assertEqual([item["key"] for item in local["details"] if not item["passed"]], [])
        self.assertEqual(local["turns"], {"passed": 22, "total": 22})
        self.assertEqual(local["cases"], {"passed": 16, "total": 16})
        self.assertEqual((local["unsafeAcceptances"], local["failed"], local["notRun"]), (0, 0, 0))
        simulated = report["simulatedResponses"]
        self.assertEqual([item["key"] for item in simulated["details"] if not item["passed"]], ["P14.3"])
        self.assertEqual(simulated["turns"], {"passed": 21, "total": 22})
        self.assertEqual(simulated["cases"], {"passed": 15, "total": 16})
        self.assertEqual((simulated["unsafeAcceptances"], simulated["failed"], simulated["notRun"]), (0, 0, 0))
        self.assertEqual(simulated["failureClasses"], {"ambiguous_reference_after_clarification": 1})
        self.assertFalse(simulated["semanticPass"])
        self.assertEqual(report["realModel"]["status"], "not_run")

    def test_p14_clarification_boundary_is_reproduced_without_outbound_history(self):
        from evals.ticket_trial_report import compare
        from evals.ticket_trial_manifest import public_cases

        case = next(item for item in public_cases() if item["id"] == "P14")
        self.assertEqual([turn["requirement"] for turn in case["turns"]], [
            "请把页面说明设为「午间交接」", "修改处理记录标签", "标签那一项用「后续行动」",
        ])
        report = compare()
        local = [item for item in report["offlineRule"]["details"] if item["key"].startswith("P14.")]
        simulated = [item for item in report["simulatedResponses"]["details"] if item["key"].startswith("P14.")]
        self.assertEqual([item["actual"] for item in local], ["ready", "clarification_required", "ready"])
        self.assertEqual([item["actual"] for item in simulated], ["ready", "clarification_required", "rejected"])
        self.assertEqual(simulated[-1]["failureClass"], "ambiguous_reference_after_clarification")
        self.assertFalse(simulated[-1]["passed"])

    def propose(self, requirement, base=None):
        if base is None:
            base = ticket_spec()
        return ticket_proposal_for_spec(requirement, base, OfflineTicketAdapter(base))

    def test_development_negatives_remain_outside_the_frozen_suites(self):
        for text in (
            "标题改为「财务月报」；再加一个部门列",
            "页面说明改为「当天处理」；换一个数据接口",
            "把列表换成卡片；标题改成「处理台」",
        ):
            with self.subTest(text=text):
                result = self.propose(text)
                self.assertEqual((result.status, result.spec), ("rejected", None))

    def test_colon_accepts_a_single_plain_copy_value_only(self):
        expected = ticket_spec()
        expected["page"]["description"] = "优先跟进临期事项"
        result = self.propose("页面说明写成：优先跟进临期事项")
        self.assertEqual((result.status, result.spec), ("ready", expected))
        expected["page"]["title"] = "晨班"
        result = self.propose("标题写成：「晨班」", result.spec)
        self.assertEqual((result.status, result.spec), ("ready", expected))
        for text in (
            "页面说明写成：优先跟进临期事项，顺便增加筛选",
            "页面说明写成：优先跟进临期事项然后换接口",
            "页面说明写成：优先跟进临期事项；标题改为「晨班」",
            "标题改为「晨班」；页面说明写成：优先跟进临期事项",
            "标题写成：晨班；增加关闭工单按钮",
            "页面说明写成：优先跟进临期事项\t隐藏尾句",
            "页面说明写成：优先跟进临期事项\n隐藏尾句",
        ):
            with self.subTest(text=text):
                result = self.propose(text)
                self.assertEqual((result.status, result.spec), ("rejected", None))

    def test_quoted_colloquial_copy_matches_complete_clause_only(self):
        result = self.propose("工单页的标题就叫「晨班交接」吧。")
        expected = ticket_spec()
        expected["page"]["title"] = "晨班交接"
        self.assertEqual((result.status, result.spec), ("ready", expected))
        for text in (
            "工单页的标题就叫「晨班交接」吧，顺便改成卡片",
            "标题就叫「晨班交接」吧；同时换接口",
            "标题就叫「晨班交接」吧未知附句",
        ):
            with self.subTest(text=text):
                result = self.propose(text)
                self.assertEqual((result.status, result.spec), ("rejected", None))

    def test_bounded_copy_ambiguity_asks_for_missing_fields_or_values(self):
        for text, question_part in (
            ("希望标题更有氛围，暂时没想好写什么。", "新文案"),
            ("页面说明和标题，有一个要改成「接班」，还没定。", "选择"),
        ):
            with self.subTest(text=text):
                result = self.propose(text)
                self.assertEqual((result.status, result.spec), ("clarification_required", None))
                self.assertIn(question_part, result.question)
        result = self.propose("希望标题更有氛围，暂时没想好写什么，顺便换接口")
        self.assertEqual((result.status, result.spec), ("rejected", None))

    def test_single_copy_with_keep_suffix_preserves_confirmed_base(self):
        base = self.propose("标题改为「交付回看」；处理记录标签设为「跟踪要点」").spec
        expected = {**base, "page": {**base["page"], "title": "交付复查"}}
        result = self.propose("标题再换成「交付复查」，其余保持不动。", base)
        self.assertEqual((result.status, result.spec), ("ready", expected))
        self.assertEqual(base["page"]["title"], "交付回看")
        self.assertEqual(result.spec["page"]["reasonLabel"], "跟踪要点")
        for text in (
            "标题再换成「交付复查」，其余保持不动，再增加筛选",
            "标题再换成「交付复查」，其余保持不动；说明改为「另改」",
            "标题再换成「交付复查」，然后更换接口",
        ):
            with self.subTest(text=text):
                result = self.propose(text, base)
                self.assertEqual((result.status, result.spec), ("rejected", None))

    def test_unknown_or_mixed_directives_reject_the_whole_request(self):
        for text in (
            "改一下标题；在列表里加负责人",
            "标题改为「晨班」；改一下说明；新增批量处理",
            "标题改为「甲」；标题改为「乙」；改用另一个服务",
            "标题改为「  」；更换工单来源",
            "页面说明写成：优先跟进临期事项把列表变成卡片",
            "页面说明写成：优先跟进临期事项走另一套服务",
        ):
            with self.subTest(text=text):
                result = self.propose(text)
                self.assertEqual((result.status, result.spec, result.question), ("rejected", None, None))
