"""Offline coverage of the opt-in workbench acceptance. Never call the provider."""

import hashlib
import io
import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from apps.api.__main__ import confirm_ticket_terminal, main
from engine.design_agent import BudgetExceeded
from engine.live_policy import MODEL, SCOPE, BUDGET
from engine.provider_config import load_provider_config
from engine.provider_transport import send_once
from engine.task_runtime import RuntimeConflict, TaskRuntime
from evals.t14 import trial_requests
from tests.test_task_runtime import DOCUMENT, MAPPING

DESIGN, EDIT = trial_requests(MODEL)
FIRST, SECOND = [json.loads(request["input"])["instruction"] for request in (DESIGN, EDIT)]


def accepted(payload):
    tool = payload["tools"][0]["name"]
    args = {"choice": "A"} if tool == "recommend_layout" else {}
    return {"status": "completed", "usage": {"input_tokens": 100, "output_tokens": 10},
            "output": [{"type": "function_call", "name": tool, "arguments": json.dumps(args)}]}


class LiveWorkbenchTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "runtime.sqlite3"
        self.transport = Mock(side_effect=accepted)
        self.confirm = Mock(return_value=True)
        self.open_runtime()
        self.addCleanup(lambda: self.runtime.close())
        self.project = self.runtime.create_project("文档管理")["id"]
        self.contract = self.runtime.import_contract(self.project, DOCUMENT, MAPPING)["id"]
        self.approval = self.create()

    def open_runtime(self):
        self.runtime = TaskRuntime(self.path, live_send=self.transport, terminal_confirm=self.confirm)

    def create(self, mode="live", calls=2):
        return self.runtime.create_live_approval(self.project, MODEL, calls, BUDGET, list(SCOPE), mode=mode)["id"]

    def preview(self, text=FIRST, approval=None):
        return self.runtime.preview_model(approval or self.approval, text, contract_id=self.contract, request_key="r1")["confirmation"]

    def start(self, ticket, mode="live", text=FIRST, approval=None):
        return self.runtime.start_run(self.project, self.contract, text, "r1", mode=mode,
                                      approval_id=approval or self.approval, confirmation=ticket)

    def test_only_fixed_requests_and_matching_mode_reach_the_prompt(self):
        with self.assertRaises(ValueError):
            self.create(calls=5)
        with self.assertRaises(ValueError):
            self.preview("私有文档")
        ticket = self.preview()
        offline = self.create("review")
        for args in ((ticket, "review", FIRST, None), (ticket, "live", "修改需求", None),
                     (self.preview(approval=offline), "live", FIRST, offline), (None, "live", FIRST, None)):
            with self.assertRaises(ValueError):
                self.start(*args)
        self.confirm.assert_not_called()
        self.transport.assert_not_called()

    def test_terminal_refusal_consumes_preview_not_budget(self):
        ticket = self.preview()
        self.confirm.return_value = False
        with self.assertRaisesRegex(RuntimeConflict, "终端"):
            self.start(ticket)
        with self.assertRaises(RuntimeConflict):
            self.start(ticket)
        self.confirm.assert_called_once()
        self.transport.assert_not_called()
        self.assertEqual(self.runtime.live_approval(self.approval)["calls"], 0)

    def test_prompt_does_not_block_reads_or_cancellation_and_rechecks_ticket(self):
        ticket = self.preview()
        def dismiss(*args):
            with ThreadPoolExecutor(1) as pool:
                pool.submit(self.runtime.dismiss_preview, self.approval, ticket).result(timeout=2)
            return True
        self.confirm.side_effect = dismiss
        with self.assertRaises(RuntimeConflict):
            self.start(ticket)
        self.transport.assert_not_called()

    def test_expiration_during_prompt_and_parallel_confirmation_are_rejected(self):
        ticket = self.preview()
        def concurrent(*args):
            with self.assertRaises(RuntimeConflict):
                self.start(ticket)
            clock.return_value += 301
            return True
        with patch('engine.live_policy.time.time', return_value=time.time()) as clock:
            self.confirm.side_effect = concurrent
            with self.assertRaises(RuntimeConflict):
                self.start(ticket)
        self.transport.assert_not_called()

    def test_two_confirmations_one_persistent_budget_across_projects(self):
        other = self.create()
        other_ticket = self.preview(approval=other)
        ticket = self.preview()
        run = self.start(ticket)
        self.assertEqual(run["execution"]["modelCalls"], 1)
        self.assertEqual(run["candidates"][0]["layout"], "split")
        trace = self.runtime.events(run["id"])[1]["payload"]["toolCalls"]
        self.assertIn("模型推荐 A", trace[-1]["result"])
        self.assertEqual(self.start(ticket), run)
        with self.assertRaises(ValueError):
            self.start(other_ticket, approval=other)
        base = self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")["activeRevision"]["id"]
        self.runtime.close()
        self.open_runtime()
        with self.assertRaises(RuntimeConflict):
            self.runtime.revise(run["id"], base, SECOND, False, confirmation=ticket)
        edit = self.runtime.preview_model(self.approval, SECOND, base_id=base)
        final = self.runtime.revise(run["id"], base, SECOND, False, confirmation=edit["confirmation"])
        usage = final["execution"]["live"]
        self.assertEqual((usage["status"], usage["spentMicroCny"], final["execution"]["modelCalls"]), ("exhausted", 560, 2))
        self.assertFalse(self.runtime.live_progress()["canContinue"])
        self.assertTrue(final["activeRevision"]["spec"]["detail"]["emphasizeFailure"])
        self.project = self.runtime.create_project("新项目")["id"]
        with self.assertRaises(BudgetExceeded):
            self.create()
        self.assertEqual(self.confirm.call_count, 2)
        self.assertEqual([call.args[0] for call in self.transport.call_args_list], [DESIGN, EDIT])

    def test_live_progress_finds_only_committed_run_across_restart_without_sending(self):
        self.assertEqual(self.runtime.live_progress(), {"canStart": True, "runId": None, "canContinue": False})
        run = self.start(self.preview())
        expected = {"canStart": False, "runId": run["id"], "canContinue": True}
        self.assertEqual(self.runtime.live_progress(), expected)
        self.runtime.close()
        self.runtime = TaskRuntime(self.path)
        self.assertEqual(self.runtime.live_progress(), {"canStart": False, "runId": None, "canContinue": False})
        self.runtime.close()
        self.open_runtime()
        self.assertEqual(self.runtime.live_progress(), expected)
        self.assertEqual(self.runtime.snapshot(run["id"]), run)
        self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        self.assertEqual(self.runtime.live_progress(), expected)
        self.transport.assert_called_once()
        self.confirm.assert_called_once()

    def test_superseded_live_version_is_only_available_as_history(self):
        run = self.start(self.preview())
        self.runtime.submit_decision(run["id"], "layout-choice", 1, "B")
        newer = self.runtime.start_run(self.project, self.contract, "新方案", "r2")
        self.runtime.submit_decision(newer["id"], "layout-choice", 1, "B")
        self.assertEqual(self.runtime.live_progress(), {"canStart": False, "runId": run["id"], "canContinue": False})
        self.transport.assert_called_once()

    def test_cancelled_acceptance_can_be_viewed_without_reopening_calls(self):
        run = self.start(self.preview())
        self.runtime.cancel(run["id"])
        self.assertEqual(self.runtime.live_progress(), {"canStart": False, "runId": run["id"], "canContinue": False})
        self.transport.assert_called_once()

    def test_precommitted_reservation_and_timeout_block_all_projects_after_restart(self):
        def timeout(payload):
            observer = TaskRuntime(self.path)
            try:
                self.assertEqual(observer.live_approval(self.approval)["attempts"][0]["status"], "pending")
            finally:
                observer.close()
            raise TimeoutError("private")
        self.transport.side_effect = timeout
        with self.assertRaisesRegex(RuntimeError, "用量未知"):
            self.start(self.preview())
        self.runtime.close()
        self.open_runtime()
        with self.assertRaises(BudgetExceeded):
            self.create()
        self.assertEqual(self.runtime.live_approval(self.approval)["status"], "blocked")
        self.transport.assert_called_once()


class LiveCliTests(unittest.TestCase):
    def ticket_prompt(self, payload, config):
        approval = {"id": "approval", "runId": "run", "calls": 1, "maxCalls": 2,
                    "spentMicroCny": 1940, "budgetMicroCny": 45000, "scope": ["requirement"]}
        with (patch("secrets.token_hex", return_value="123456"), patch("builtins.input", return_value="123456"),
              patch("sys.stdout", io.StringIO()) as output):
            self.assertTrue(confirm_ticket_terminal(payload, approval, {"expires_at": time.time() + 300}, config))
        return output.getvalue()

    def test_ticket_prompt_distinguishes_spend_reserve_and_approval_budget(self):
        prompt = self.ticket_prompt(DESIGN, load_provider_config({}))
        self.assertIn("本次预留 ¥0.018432", prompt)
        self.assertIn("审批预算 ¥0.045000", prompt)
        self.assertIn("估算已用 ¥0.001940", prompt)
        self.assertIn("未核实单次强制费用上限请取消", prompt)
        self.assertIn("协议 responses", prompt)

    def test_ticket_prompt_matches_the_bytes_sent_to_each_provider(self):
        from engine.natural_language_spec import ticket_observation
        from engine.responses_adapter import build_request
        from engine.trusted_ticket import ticket_spec

        for values in ({}, {"FRONTCRAFT_PROVIDER": "bailian", "DASHSCOPE_WORKSPACE_ID": "ws-example",
                            "DASHSCOPE_MODEL": "qwen-plus"}):
            config = load_provider_config(values)
            with self.subTest(provider=config.provider):
                instruction = "把标题改为「晨班工单」"
                payload = build_request(config.model, "ticket_page_spec", instruction,
                                        ticket_observation(ticket_spec(), instruction))
                prompt = self.ticket_prompt(payload, config)
                connection = Mock()
                connection.getresponse.return_value.status = 429
                with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                    send_once("fixture-secret", payload, config, Mock(return_value=connection))
                connection.request.assert_called_once()
                body = connection.request.call_args.kwargs["body"]
                self.assertIn(hashlib.sha256(body).hexdigest(), prompt)
                self.assertIn(f"POST {config.base_url}{config.request_path}", prompt)
                self.assertEqual(json.loads(prompt[prompt.index("{"):]), json.loads(body))
                self.assertNotIn("fixture-secret", prompt)

    def test_prompt_shows_exact_payload_and_requires_the_fresh_code(self):
        from apps.api.__main__ import confirm_terminal
        from engine.live_policy import LiveApproval
        row = {"id": "approval", "project_id": "project", "expires": int(time.time()) + 300}
        for answer, expected in [("", False), ("yes", False), ("123456", True)]:
            with (patch("secrets.token_hex", return_value="123456"), patch("builtins.input", return_value=answer),
                  patch("sys.stdout", io.StringIO()) as output):
                result = confirm_terminal(DESIGN, ["design", "contract", "untrusted"], row, LiveApproval(2, BUDGET))
            self.assertEqual(result, expected)
            self.assertIn(FIRST, output.getvalue())
            self.assertIn("0.018432", output.getvalue())
            self.assertNotIn("untrusted", output.getvalue())

    def test_design_prompt_also_displays_bailian_wire_format(self):
        from apps.api.__main__ import confirm_terminal
        from engine.live_policy import LiveApproval

        config = load_provider_config({"FRONTCRAFT_PROVIDER": "bailian", "DASHSCOPE_WORKSPACE_ID": "ws-example",
                                       "DASHSCOPE_MODEL": "qwen-plus"})
        row = {"id": "approval", "project_id": "project", "expires": time.time() + 300}
        with patch("builtins.input", return_value=""), patch("sys.stdout", io.StringIO()) as output:
            self.assertFalse(confirm_terminal({**DESIGN, "model": config.model}, ["design", "contract"],
                                              row, LiveApproval(2, BUDGET), config))
        prompt = output.getvalue()
        body = json.loads(prompt[prompt.index("{"):])
        self.assertIn("messages", body)
        self.assertNotIn("input", body)

    def test_explicit_live_start_only_installs_transport_never_calls_it(self):
        home = self.enterContext(TemporaryDirectory())
        db = str(Path(home) / "FrontCraft/runtime.sqlite3")
        with (patch.dict(os.environ, LOCALAPPDATA=home, DEEPSEEK_API_KEY="fixture"),
              patch("sys.argv", ["api", "--db", db, "--workbench", "--live"]), patch.object(Path, "is_file", return_value=True),
              patch("sys.stdin.isatty", return_value=True), patch("sys.stdout") as out,
              patch("apps.api.__main__.create_server") as server, patch("apps.api.__main__.send_once") as send):
            self.assertEqual(main(), 0)
            self.assertTrue(callable(server.call_args.kwargs["terminal_confirm"]))
            self.assertTrue(callable(server.call_args.kwargs["live_send"]))
            self.assertNotIn("ticket_model_send_for_testing", server.call_args.kwargs)
            self.assertNotIn("test-fixture", str(out.write.call_args_list))
            send.assert_not_called()

    def test_live_start_uses_bailian_preset_without_network_call(self):
        home = self.enterContext(TemporaryDirectory())
        db = str(Path(home) / "FrontCraft/runtime.sqlite3")
        with (patch.dict(os.environ, LOCALAPPDATA=home, FRONTCRAFT_PROVIDER="bailian",
                         DASHSCOPE_WORKSPACE_ID="ws-example", DASHSCOPE_MODEL="qwen-plus",
                         DASHSCOPE_API_KEY="fixture"),
              patch("sys.argv", ["api", "--db", db, "--workbench", "--live"]),
              patch.object(Path, "is_file", return_value=True), patch("sys.stdin.isatty", return_value=True),
              patch("sys.stdout"), patch("apps.api.__main__.create_server") as server,
              patch("apps.api.__main__.send_once", return_value={}) as send):
            self.assertEqual(main(), 0)
            server.call_args.kwargs["live_send"]({"input": "synthetic"})
            config = send.call_args.args[2]
            self.assertEqual(config.provider, "bailian")
            self.assertEqual(config.api_key_env, "DASHSCOPE_API_KEY")

    def test_ticket_live_cli_binds_the_fixed_provider_transport_without_sending(self):
        home = self.enterContext(TemporaryDirectory())
        db = str(Path(home) / "FrontCraft/runtime.sqlite3")
        with (patch.dict(os.environ, LOCALAPPDATA=home, DEEPSEEK_API_KEY="fixture"),
              patch("sys.argv", ["api", "--db", db, "--workbench", "--ticket-live"]),
              patch.object(Path, "is_file", return_value=True), patch("sys.stdin.isatty", return_value=True),
              patch("sys.stdout.isatty", return_value=True), patch("sys.stdout"),
              patch("apps.api.__main__.create_server") as server, patch("apps.api.__main__.send_once") as send):
            self.assertEqual(main(), 0)
            self.assertTrue(callable(server.call_args.kwargs["ticket_live_send"]))
            self.assertTrue(callable(server.call_args.kwargs["ticket_live_confirm"]))
            self.assertEqual(server.call_args.kwargs["ticket_live_provider"], "deepseek")
            self.assertEqual(server.call_args.kwargs["ticket_live_model"], "deepseek-flash")
            server.call_args.kwargs["ticket_live_send"]({"model": "deepseek-flash", "input": "synthetic",
                                                            "max_output_tokens": 1})
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0], "fixture")

    def test_qwen4_ticket_cli_blocks_unpriced_region_and_over_budget_before_start(self):
        home = self.enterContext(TemporaryDirectory())
        db = str(Path(home) / "FrontCraft/runtime.sqlite3")
        for region, reason in (("cn-beijing", "0.089600"), ("us-east-1", "地域")):
            for extra in ([], ["--ticket-combo", "full", "46", "50000", "a" * 64]):
                with (patch.dict(os.environ, LOCALAPPDATA=home, FRONTCRAFT_PROVIDER="bailian",
                                 DASHSCOPE_WORKSPACE_ID="ws-example", DASHSCOPE_MODEL="qwen4-max",
                                 DASHSCOPE_REGION=region, DASHSCOPE_API_KEY="fixture"),
                      patch("sys.argv", ["api", "--db", db, "--workbench", "--ticket-live", *extra]),
                      patch.object(Path, "is_file", return_value=True), patch("sys.stdin.isatty", return_value=True),
                      patch("sys.stdout.isatty", return_value=True), patch("sys.stderr", io.StringIO()) as stderr,
                      patch("apps.api.__main__.create_server") as server, patch("apps.api.__main__.send_once") as send,
                      self.assertRaises(SystemExit) as error):
                    main()
                self.assertEqual(error.exception.code, 2)
                self.assertIn(reason, stderr.getvalue())
                self.assertNotIn("ws-example", stderr.getvalue())
                server.assert_not_called()
                send.assert_not_called()

    def test_ticket_live_cli_cannot_share_design_live_or_build_browser_mode(self):
        home = self.enterContext(TemporaryDirectory())
        db = str(Path(home) / "FrontCraft/runtime.sqlite3")
        server = self.enterContext(patch("apps.api.__main__.create_server"))
        for extra in (("--live",), ("--build-cache", "cache"),
                      ("--browser-cache", "cache", "--browser-evidence", "evidence", "--playwright-path", "pw")):
            with self.subTest(extra=extra):
                with (patch.dict(os.environ, LOCALAPPDATA=home, DEEPSEEK_API_KEY="fixture"),
                      patch("sys.argv", ["api", "--db", db, "--workbench", "--ticket-live", *extra]),
                      patch.object(Path, "is_file", return_value=True), patch("sys.stdin.isatty", return_value=True),
                      patch("sys.stdout.isatty", return_value=True), patch("sys.stderr", io.StringIO()) as stderr,
                      self.assertRaises(SystemExit) as error):
                    main()
                self.assertEqual(error.exception.code, 2)
        server.assert_not_called()

    def test_invalid_live_start_never_opens_a_server(self):
        home = self.enterContext(TemporaryDirectory())
        db = str(Path(home) / "FrontCraft/runtime.sqlite3")
        server = self.enterContext(patch('apps.api.__main__.create_server'))
        for host, path, tty, key, message in [('0.0.0.0', db, True, 'fixture', '127.0.0.1'),
                                               ('127.0.0.1', db, False, 'fixture', '终端'),
                                               ('127.0.0.1', db, True, '', 'DEEPSEEK_API_KEY'),
                                               ('127.0.0.1', 'other.db', True, 'fixture', 'runtime.sqlite3')]:
            with (patch.dict(os.environ, LOCALAPPDATA=home, DEEPSEEK_API_KEY=key),
                  patch('sys.argv', ['api', '--db', path, '--host', host, '--workbench', '--live']),
                  patch('sys.stdin.isatty', return_value=tty), patch('sys.stdout.isatty', return_value=tty),
                  patch('sys.stderr', io.StringIO()) as stderr, self.assertRaises(SystemExit)):
                main()
            self.assertIn(message, stderr.getvalue())
        server.assert_not_called()
