import unittest
from unittest.mock import Mock, call

from generator import document_spec
from runner.repair import RepairExercise


class RepairExerciseTests(unittest.TestCase):
    def setUp(self):
        self.spec = document_spec("split")

    def test_repair_creates_child_version_and_rechecks_after_build(self):
        build = Mock(side_effect=[
            {"result": "passed", "projectHash": "same-build", "summary": "构建通过"},
            {"result": "passed", "projectHash": "same-build", "summary": "构建通过"},
        ])
        browser = Mock(side_effect=[
            {"result": "failed", "stage": "browser", "step": "viewport_390", "summary": "长文件名溢出",
             "viewports": [{"width": 390, "overflow": 122, "drawer": True}], "evidence": [{"path": "a/390.png"}]},
            {"result": "passed", "stage": "browser", "step": "done", "summary": "T06/T08 通过",
             "viewports": [{"width": 390, "overflow": 0, "drawer": True}], "evidence": []},
        ])
        result = RepairExercise(build, browser, max_attempts=3).run(self.spec, "long-name-overflow")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(len(result["revisions"]), 2)
        self.assertIsNone(result["revisions"][0]["parentId"])
        self.assertEqual(result["revisions"][1]["parentId"], result["revisions"][0]["id"])
        self.assertEqual(result["revisions"][0]["spec"], self.spec)
        self.assertEqual(result["revisions"][1]["spec"], self.spec)
        self.assertEqual(result["revisions"][0]["browser"]["evidence"][0]["path"], "a/390.png")
        build.assert_has_calls([call(self.spec), call(self.spec)])
        self.assertEqual(browser.call_args_list[0].kwargs["build_project_hash"], "same-build")
        self.assertEqual(browser.call_args_list[0].kwargs["fixture"], "long-name-overflow")
        self.assertEqual(browser.call_args_list[0].kwargs["attempt"], 0)
        self.assertEqual(browser.call_args_list[1].kwargs["attempt"], 1)

    def test_unrepairable_fixture_stops_after_repeated_failure(self):
        build = Mock(return_value={"result": "passed", "projectHash": "same", "summary": "构建通过"})
        browser = Mock(return_value={
            "result": "failed", "stage": "browser", "step": "viewport_390", "summary": "固定溢出",
            "viewports": [{"width": 390, "overflow": 900, "drawer": True}], "evidence": [{"path": "same/390.png"}],
        })
        result = RepairExercise(build, browser, max_attempts=3).run(self.spec, "unrepairable-overflow")
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["stopReason"], "repeated_failure")
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(len(result["revisions"]), 2)
        self.assertEqual(result["revisions"][1]["parentId"], result["revisions"][0]["id"])
        self.assertEqual(build.call_count, 2)
        self.assertEqual(browser.call_count, 2)

    def test_infrastructure_block_is_not_counted_as_repair_attempt(self):
        build = Mock(return_value={"result": "blocked", "stage": "docker", "summary": "Docker 不可用"})
        browser = Mock()
        result = RepairExercise(build, browser).run(self.spec, "long-name-overflow")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["attempts"], 0)
        self.assertEqual(result["stopReason"], "build_blocked")
        browser.assert_not_called()

    def test_failure_outside_fixed_overflow_is_not_repaired(self):
        build = Mock(return_value={"result": "passed", "projectHash": "same"})
        browser = Mock(return_value={"result": "failed", "step": "list_retry", "viewports": []})
        result = RepairExercise(build, browser).run(self.spec, "long-name-overflow")
        self.assertEqual(result["stopReason"], "unexpected_failure")
        build.assert_called_once()

    def test_rejects_unknown_fixture_and_non_sample_spec(self):
        build, browser = Mock(), Mock()
        exercise = RepairExercise(build, browser)
        with self.assertRaises(ValueError):
            exercise.run(self.spec, "arbitrary-css")
        for spec in ({**self.spec, "api": {}}, document_spec("table-drawer"), {**self.spec, "fixture": "nowrap"}):
            with self.assertRaises(ValueError):
                exercise.run(spec, "long-name-overflow")
        build.assert_not_called()
        browser.assert_not_called()

    def test_budget_is_bounded(self):
        for limit in (0, 4, True, 1.5):
            with self.assertRaises(ValueError):
                RepairExercise(Mock(), Mock(), max_attempts=limit)


if __name__ == "__main__":
    unittest.main()
