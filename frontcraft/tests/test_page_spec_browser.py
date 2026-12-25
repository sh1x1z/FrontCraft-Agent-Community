import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from engine.trusted_ticket import ticket_spec
from runner.page_spec_browser import PageSpecBrowserCheck, _browser_environment


class PageSpecBrowserCheckTests(unittest.TestCase):
    def test_browser_subprocess_environment_does_not_inherit_api_credentials(self):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "must-not-be-forwarded", "PATH": os.environ["PATH"]}):
            environment = _browser_environment(Path("cache"), Path("playwright"), "工单", None)
        self.assertNotIn("DEEPSEEK_API_KEY", environment)
        self.assertEqual(environment["npm_config_offline"], "true")

    def test_untrusted_spec_is_rejected_before_creating_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runner = PageSpecBrowserCheck(root / "npm", root / "evidence", root / "playwright")
            spec = ticket_spec()
            spec["api"]["listPath"] = "https://example.invalid/tickets"

            report = runner(spec, build_project_hash="untrusted")

            self.assertEqual(report["result"], "blocked")
            self.assertEqual(report["stage"], "template")
            self.assertFalse((root / "evidence").exists())

    def test_browser_requires_the_hash_of_the_exact_confirmed_spec(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runner = PageSpecBrowserCheck(root / "npm", root / "evidence", root / "playwright")
            spec = ticket_spec()
            spec["page"]["title"] = "值班工单"

            report = runner(spec, build_project_hash="stale-build-hash")

            self.assertEqual(report["result"], "blocked")
            self.assertEqual(report["summary"], "浏览器检查规格与已通过构建不一致")
            self.assertFalse((root / "evidence").exists())


if __name__ == "__main__":
    unittest.main()
