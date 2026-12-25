import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from runner import sample_api_drill


class SampleApiDrillTests(unittest.TestCase):
    def test_build_failure_stops_before_browser_check(self):
        failed_build = {"result": "blocked", "stage": "install"}
        with patch.object(sample_api_drill.DockerBuild, "__call__", return_value=failed_build), \
                patch.object(sample_api_drill, "BrowserCheck") as browser_check:
            report = sample_api_drill.run_drill(Path("cache"), Path("playwright"), Path("evidence"))

        browser_check.assert_not_called()
        self.assertEqual(report["status"], "blocked")
        self.assertIsNone(report["browser"])

    def test_browser_check_is_bound_to_passed_build_hash_and_local_api(self):
        passed_build = {"result": "passed", "projectHash": "a" * 64}
        passed_browser = {"result": "passed", "summary": "T11 passed"}
        browser = Mock(return_value=passed_browser)
        with patch.object(sample_api_drill.DockerBuild, "__call__", return_value=passed_build), \
                patch.object(sample_api_drill, "BrowserCheck", return_value=browser) as browser_check:
            report = sample_api_drill.run_drill(Path("cache"), Path("playwright"), Path("evidence"))

        browser_check.assert_called_once_with(Path("cache"), Path("evidence"), Path("playwright"))
        browser.assert_called_once()
        kwargs = browser.call_args.kwargs
        self.assertEqual(kwargs["build_project_hash"], "a" * 64)
        self.assertEqual(kwargs["api_mode"], "local-sample")
        self.assertEqual(report["status"], "passed")


if __name__ == "__main__":
    unittest.main()
