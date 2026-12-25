import unittest

from evals.ticket_clarification_assist_report import report
from evals.ticket_trial_report import compare as compare_public_trial


class ClarificationAssistReportTests(unittest.TestCase):
    def test_assist_report_is_separate_from_public_trial(self):
        result = report()
        self.assertEqual(result["suite"], "ticket-clarification-assist-v1")
        self.assertFalse(result["boundary"]["modelPrediction"])
        self.assertFalse(result["boundary"]["includedInPublicTrialDenominator"])
        public = compare_public_trial()
        self.assertEqual(public["offlineRule"]["cases"], {"passed": 16, "total": 16})
        self.assertEqual(public["offlineRule"]["turns"], {"passed": 22, "total": 22})
        self.assertEqual(public["simulatedResponses"]["cases"], {"passed": 15, "total": 16})
        self.assertEqual(public["simulatedResponses"]["turns"], {"passed": 21, "total": 22})
        self.assertEqual(public["simulatedResponses"]["failureClasses"],
                         {"ambiguous_reference_after_clarification": 1})
        self.assertFalse(public["simulatedResponses"]["semanticPass"])
        self.assertEqual(result["boundary"]["realModelCalls"], 0)
        self.assertEqual(result["scenarios"]["total"], 5)
        self.assertEqual(result["scenarios"]["fillDraft"], 2)
        self.assertEqual(result["scenarios"]["cancel"], 1)
        self.assertEqual(result["scenarios"]["retype"], 1)
        self.assertEqual(result["scenarios"]["switchTask"], 1)
        self.assertEqual(result["scenarios"]["singleCandidate"], 4)
        self.assertEqual(result["scenarios"]["multiCandidate"], 1)
        self.assertEqual(result["caseDetails"][0], {
            "id": "A01", "reference": "P14.3", "opening": "修改处理记录标签",
            "candidateFields": ["reasonLabel"], "action": "fill", "field": "reasonLabel",
            "value": "后续行动", "draft": "处理记录标签改为「后续行动」",
        })
        self.assertEqual(result["boundary"]["manualFieldSelection"], True)
        self.assertEqual(result["boundary"]["modelPrediction"], False)
        self.assertEqual([case["action"] for case in result["caseDetails"][1:4]],
                         ["cancel", "retype", "switch_task"])
        self.assertEqual(result["caseDetails"][2]["retyped"], "页面说明改为「重新输入」")
        self.assertEqual(result["caseDetails"][3]["action"], "switch_task")
        self.assertEqual(result["caseDetails"][-1], {
            "id": "A05", "reference": "dual-field-ambiguity",
            "opening": "页面说明和标题，有一个要改成「接班」，还没定。",
            "candidateFields": ["description", "title"], "action": "fill",
            "field": "title", "value": "接班", "draft": "标题改为「接班」",
        })
