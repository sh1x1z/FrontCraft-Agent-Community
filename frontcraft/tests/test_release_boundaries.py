import io
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from apps.api.__main__ import main
from apps.api.server import create_server
from engine.ticket_model import ticket_model_response


ROOT = Path(__file__).resolve().parents[1]


class ReleaseBoundaryTests(unittest.TestCase):
    def test_default_api_runtime_has_no_live_ticket_transport(self):
        with TemporaryDirectory() as directory:
            server = create_server(Path(directory) / "runtime.sqlite3")
            try:
                self.assertFalse(server.runtime.live_enabled)
                self.assertFalse(hasattr(server.runtime, "_ticket_model_send_for_testing"))
                self.assertEqual(ticket_model_response.__module__, "engine.ticket_model")
            finally:
                server.server_close()

    def test_cli_rejects_only_unapproved_ticket_transport_controls_before_server_creation(self):
        server = self.enterContext(patch("apps.api.__main__.create_server"))
        for flag in ("--ticket-model-send-for-testing", "--ticket-sender"):
            with self.subTest(flag=flag):
                with (
                    patch.object(sys, "argv", ["frontcraft", "--db", "unused.sqlite3", flag]),
                    patch("sys.stderr", new_callable=io.StringIO) as stderr,
                    self.assertRaises(SystemExit) as error,
                ):
                    main()
                self.assertEqual(error.exception.code, 2)
                self.assertIn(flag, stderr.getvalue())
        server.assert_not_called()

    def test_workbench_source_has_no_ticket_live_switch_or_credential_surface(self):
        source = (ROOT / "apps/workbench/src/ExternalContract.vue").read_text(encoding="utf-8")
        for forbidden in (
            "ticket-live",
            "ticket_model_send_for_testing",
            "DEEPSEEK_API_KEY",
            "/ticket-model/live",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)

    def test_ticket_approval_panel_cannot_send_or_persist_credentials(self):
        source = (ROOT / "apps/workbench/src/TicketApproval.vue").read_text(encoding="utf-8")
        self.assertIn("/ticket-model/live/approvals", source)
        self.assertIn("/ticket-model/live/preview", source)
        self.assertIn("/ticket-model/live/dismiss", source)
        for forbidden in ("/submit", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY",
                          "Authorization", "localStorage", "sessionStorage"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)

    def test_ticket_submit_is_local_only_and_credential_free(self):
        source = (ROOT / "apps/workbench/src/TicketLiveSubmit.vue").read_text(encoding="utf-8")
        self.assertIn("/submit", source)
        for forbidden in ("https:", "http:", "API_KEY", "Authorization", "localStorage", "sessionStorage"):
            self.assertNotIn(forbidden, source)

    def test_ticket_live_server_cannot_enable_build_or_browser_runner(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            sender = lambda payload: {"status": "completed"}
            with self.assertRaisesRegex(ValueError, "不能与构建或浏览器模式"):
                create_server(root / "build.sqlite3", ticket_live_send=sender, build_cache=root / "cache")
            with self.assertRaisesRegex(ValueError, "不能与构建或浏览器模式"):
                create_server(
                    root / "browser.sqlite3", ticket_live_send=sender,
                    browser_cache=root / "browser-cache", browser_evidence=root / "evidence",
                    playwright_path=root / "playwright.exe",
                )
