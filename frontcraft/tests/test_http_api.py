import io
import json
import socket
import unittest
from copy import deepcopy
from http.client import HTTPConnection
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep
from urllib.parse import urlparse
from unittest.mock import Mock, patch
from zipfile import ZipFile

from apps.api.server import create_server
from engine.task_runtime import TaskRuntime
from engine.ticket_model import ticket_model_response
from engine.trusted_ticket import ticket_inputs, ticket_spec
from generator.migration_drill import ticket_project_files, ticket_project_hash

ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = json.loads((ROOT / "examples/documents/documents.openapi.json").read_text(encoding="utf-8"))
MAPPING = json.loads((ROOT / "examples/documents/page-mapping.json").read_text(encoding="utf-8"))


class HttpApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.start_server()
        self.addCleanup(self.close_server)

    def start_server(self, runtime=None, **options):
        self.server = create_server(runtime or Path(self.temp_dir.name) / "runtime.sqlite3", **options)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)

    def close_server(self):
        self.connection.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, method, path, payload=None, *, headers=None):
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {**({"Content-Type": "application/json"} if body is not None else {}), **(headers or {})}
        self.connection.request(method, path, body=body, headers=headers)
        response = self.connection.getresponse()
        content = response.read()
        return response.status, dict(response.getheaders()), content

    def json_request(self, method, path, payload=None):
        status, headers, content = self.request(method, path, payload)
        return status, headers, json.loads(content)

    def create_run(self):
        status, _, project = self.json_request("POST", "/projects", {"name": "文档管理"})
        self.assertEqual(status, 201)
        status, _, contract = self.json_request(
            "POST", f"/projects/{project['id']}/contracts", {"document": DOCUMENT, "mapping": MAPPING}
        )
        self.assertEqual(status, 201)
        status, _, run = self.json_request(
            "POST", f"/projects/{project['id']}/runs",
            {"contractId": contract["id"], "requirement": "优先使用 B 分栏", "requestKey": "http-1"},
        )
        self.assertEqual(status, 201)
        return project, contract, run

    def test_synthetic_ticket_api_serves_only_read_only_mapped_get_routes(self):
        status, _, listing = self.json_request("GET", "/api/tickets?state=OPEN&pageIndex=1&pageSize=2")
        self.assertEqual(status, 200)
        self.assertEqual(listing["data"]["records"][0]["ticketKey"], "TCK-104")
        self.assertEqual(listing["totalCount"], 2)
        self.assertEqual((listing["pageIndex"], listing["pageSize"]), (1, 2))

        status, _, ticket = self.json_request("GET", "/api/tickets/TCK-104")
        self.assertEqual(status, 200)
        self.assertEqual(ticket["subject"], "无法重置登录密码")
        status, _, missing = self.json_request("GET", "/api/tickets/unknown")
        self.assertEqual(status, 404)
        self.assertEqual(missing["error"]["code"], "not_found")

        status, _, invalid = self.json_request("GET", "/api/tickets?unknown=value")
        self.assertEqual(status, 400)
        status, _, filtered = self.json_request("GET", "/api/tickets?subject=%E9%87%8D%E7%BD%AE")
        self.assertEqual((status, filtered["totalCount"]), (200, 1))
        status, _, duplicate = self.json_request("GET", "/api/tickets?state=OPEN&state=CLOSED")
        self.assertEqual(status, 400)
        status, _, bad_page = self.json_request("GET", "/api/tickets?pageIndex=0")
        self.assertEqual(status, 400)
        status, _, rejected = self.json_request("POST", "/api/tickets", {})
        self.assertEqual(status, 405)
        self.assertEqual(rejected["error"]["code"], "method_not_allowed")
        for method in ("PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                status, _, rejected = self.json_request(method, "/api/tickets/TCK-104")
                self.assertEqual(status, 405)
                self.assertEqual(rejected["error"]["code"], "method_not_allowed")

    def test_page_spec_api_persists_and_checks_only_confirmed_fixed_ticket_spec(self):
        project = self.json_request("POST", "/projects", {"name": "自然语言工单"})[2]
        spec = ticket_spec()
        spec["page"]["title"] = "值班工单"
        status, _, version = self.json_request("POST", f"/projects/{project['id']}/page-specs", {
            "requirement": "便于值班人员查看工单", "spec": spec,
        })
        self.assertEqual(status, 201)
        self.assertEqual(version["spec"]["page"]["title"], "值班工单")
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [version])

        build = Mock()
        project_hash = ticket_project_hash(ticket_project_files(spec))
        build.build_ticket.return_value = {"result": "passed", "projectHash": project_hash}
        browser = Mock(return_value={"result": "passed", "projectHash": project_hash, "summary": "browser passed"})
        self.server.runtime._build_runner = build
        self.server.runtime._page_spec_browser_runner = browser
        status, _, check = self.json_request("POST", f"/page-specs/{version['id']}/check", {})
        self.assertEqual(status, 201)
        self.assertEqual(check["result"], "passed")
        self.assertEqual(check["sourceHash"], version["sourceHash"])
        self.assertEqual(self.json_request("GET", f"/page-spec-checks/{check['id']}")[2], check)
        self.assertEqual(self.json_request("GET", f"/page-specs/{version['id']}/checks")[2], [check])
        build.build_ticket.assert_called_once_with(spec)
        browser.assert_called_once_with(spec, build_project_hash=project_hash)

    def create_ticket_run(self):
        document, mapping = ticket_inputs()
        project = self.json_request("POST", "/projects", {"name": "合成工单"})[2]
        contract = self.json_request("POST", f"/projects/{project['id']}/contracts", {
            "document": document, "mapping": mapping,
        })[2]
        run = self.json_request("POST", f"/projects/{project['id']}/runs", {
            "contractId": contract["id"], "requirement": "生成 B 分栏", "requestKey": "offline-ticket", "mode": "fixed",
        })[2]
        decision = run["pendingDecision"]
        run = self.json_request("POST", f"/runs/{run['id']}/decisions", {
            "decisionId": decision["id"], "version": decision["version"], "choice": "B",
        })[2]
        return project, run

    def test_offline_ticket_proposal_reports_three_states_without_saving(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/page-spec-proposal"
        status, _, proposal = self.json_request("POST", endpoint, {
            "requirement": "请把标题改成「值班工单」；将处理记录标签设为「处置说明」",
        })
        self.assertEqual(status, 200)
        self.assertEqual(proposal["status"], "ready")
        expected = ticket_spec()
        expected["page"].update(title="值班工单", reasonLabel="处置说明")
        self.assertEqual(proposal["spec"], expected)
        self.assertIsNone(proposal["question"])
        self.assertEqual(proposal["changes"], [
            {"field": field, "label": label, "before": ticket_spec()["page"][field], "after": expected["page"][field]}
            for field, label in (("title", "标题"), ("reasonLabel", "处理记录标签"))
        ])
        self.assertEqual(proposal["changeReview"]["risk"], "low")
        self.assertEqual(proposal["changeReview"]["labels"], ["copy-only"])
        for instruction, expected_status in [
            ("改一下标题", "clarification_required"),
            ("请把标题改成「值班工单」；增加关闭工单按钮", "rejected"),
            ("将标题改为「值班工单」；将标题改为「另一个标题」", "clarification_required"),
        ]:
            with self.subTest(instruction=instruction):
                status, _, proposal = self.json_request("POST", endpoint, {"requirement": instruction})
                self.assertEqual((status, proposal["status"]), (200, expected_status))
                self.assertIsNone(proposal["spec"])
                self.assertEqual(proposal["changes"], [])
                self.assertIsNone(proposal["changeReview"])
                if expected_status == "clarification_required":
                    self.assertTrue(proposal["question"])
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [])
        self.assertEqual(self.json_request("POST", endpoint, {"requirement": ""})[0], 400)
        self.assertEqual(self.json_request("POST", endpoint, {"requirement": "标题", "mode": "live"})[0], 400)

    def test_ticket_review_rejects_stale_and_foreign_bases(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/page-spec-proposal"
        first = {"requirement": "标题改为「值班工单」"}
        candidate = self.json_request("POST", endpoint, first)[2]
        status, _, saved = self.json_request("POST", endpoint + "/confirm", {**first, "spec": candidate["spec"]})
        self.assertEqual(status, 200)
        self.assertEqual(self.json_request("POST", endpoint, first)[0], 409)
        self.assertEqual(self.json_request("POST", endpoint, {**first, "baseId": saved["id"]})[0], 200)
        _, other_run = self.create_ticket_run()
        other_endpoint = f"/runs/{other_run['id']}/page-spec-proposal"
        self.assertIn(self.json_request("POST", other_endpoint, {**first, "baseId": saved["id"]})[0], (404, 409))
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [saved])

    def test_ticket_review_cannot_confirm_a_proposal_after_its_base_was_advanced(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/page-spec-proposal"
        stale = self.json_request("POST", endpoint, {"requirement": "标题改为「旧版本」"})[2]
        current = self.json_request("POST", endpoint, {"requirement": "标题改为「新版本」"})[2]
        status, _, saved = self.json_request("POST", endpoint + "/confirm", {
            "requirement": "标题改为「新版本」", "spec": current["spec"], "review": current["review"],
        })
        self.assertEqual(status, 200)
        status, _, error = self.json_request("POST", endpoint + "/confirm", {
            "requirement": "标题改为「旧版本」", "spec": stale["spec"], "review": stale["review"],
        })
        self.assertEqual(status, 409)
        self.assertEqual(error["error"]["code"], "conflict")
        versions = self.json_request("GET", f"/projects/{project['id']}/page-specs")[2]
        self.assertEqual(versions, [saved])

    def test_offline_ticket_proposal_refuses_non_ticket_run(self):
        _, _, run = self.create_run()
        status, _, _ = self.json_request("POST", f"/runs/{run['id']}/page-spec-proposal", {
            "requirement": "把标题改成「值班工单」",
        })
        self.assertEqual(status, 409)

    def test_ticket_copy_clarification_does_not_infer_later_field(self):
        project, run = self.create_ticket_run()
        offline = f"/runs/{run['id']}/page-spec-proposal"
        model = f"/runs/{run['id']}/ticket-model"
        versions = f"/projects/{project['id']}/page-specs"
        first = "页面说明写成：优先跟进临期事项"
        status, _, proposal = self.json_request("POST", offline, {"requirement": first})
        self.assertEqual((status, proposal["status"]), (200, "ready"))
        status, _, saved = self.json_request("POST", offline + "/confirm", {
            "requirement": first, "spec": proposal["spec"],
        })
        self.assertEqual(status, 200)
        for instruction, expected in (
            ("修改处理记录标签", "clarification_required"),
            ("标签那一项用「后续行动」", "rejected"),
            ("处理记录标签改为「后续行动」", "ready"),
        ):
            with self.subTest(instruction=instruction):
                body = {"baseId": saved["id"], "requirement": instruction}
                status, _, direct = self.json_request("POST", offline, body)
                self.assertEqual((status, direct["status"]), (200, expected))
                status, _, preview = self.json_request("POST", model + "/preview", body)
                self.assertEqual(status, 201)
                self.assertEqual(json.loads(preview["payload"]["input"]), {
                    "instruction": instruction, "operations": ["listTickets", "getTicket"], "layout": "split",
                    "fields": ["ticketKey", "subject", "state", "changedAt", "resolution"],
                    "currentCopy": {field: saved["spec"]["page"][field]
                                    for field in ("title", "description", "reasonLabel")},
                })
                status, _, simulated = self.json_request("POST", model + "/submit", {"requestId": preview["id"]})
                self.assertEqual((status, simulated["status"], simulated["spec"]), (200, expected, direct["spec"]))
                self.assertEqual(simulated["changes"], direct["changes"])
                self.assertEqual(simulated["changeReview"], direct["changeReview"])
                if expected != "ready":
                    self.assertIsNone(direct["spec"])
                self.assertEqual(self.json_request("GET", versions)[2], [saved])
        expected_spec = {**saved["spec"], "page": {**saved["spec"]["page"], "reasonLabel": "后续行动"}}
        self.assertEqual(direct["spec"], expected_spec)

    def test_ticket_model_preview_binds_exact_payload_run_and_expiration_without_saving(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model/preview"
        with patch("engine.ticket_model.send_once") as send:
            status, _, preview = self.json_request("POST", endpoint, {"requirement": "简化值班页面标题"})
        send.assert_not_called()
        self.assertEqual(status, 201)
        self.assertEqual(preview["mode"], "simulated")
        self.assertEqual(preview["runId"], run["id"])
        self.assertIsNone(preview["baseId"])
        self.assertGreater(preview["expiresAt"], 0)
        input_value = json.loads(preview["payload"]["input"])
        self.assertEqual(input_value["instruction"], "简化值班页面标题")
        self.assertEqual(set(input_value), {"instruction", "operations", "layout", "fields", "currentCopy"})
        self.assertNotIn("pendingField", input_value)
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [])
        self.assertEqual(self.json_request("POST", endpoint, {"requirement": "测试", "mode": "live"})[0], 400)
        _, _, other = self.create_run()
        self.assertEqual(self.json_request("POST", f"/runs/{other['id']}/ticket-model/preview",
                                          {"requirement": "简化标题"})[0], 409)
        self.assertEqual(self.json_request("POST", f"/runs/{other['id']}/ticket-model/dismiss",
                                          {"requestId": preview["id"]})[0], 404)
        self.assertEqual(self.json_request("POST", f"/runs/{run['id']}/ticket-model/dismiss",
                                          {"requestId": preview["id"]})[0], 200)

    def test_ticket_model_submit_consumes_exact_preview_and_records_simulated_usage(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        _, _, preview = self.json_request("POST", endpoint + "/preview", {"requirement": "把标题改为「值班工单」"})
        request = {"requestId": preview["id"]}
        self.assertEqual(self.json_request("POST", endpoint + "/submit", {**request, "payload": {}})[0], 400)
        status, _, result = self.json_request("POST", endpoint + "/submit", request)
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["spec"]["page"]["title"], "值班工单")
        self.assertEqual(result["mode"], "simulated")
        self.assertGreater(result["usage"]["inputTokens"], 0)
        self.assertEqual(self.json_request("POST", endpoint + "/submit", request)[0], 409)
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [])

    def test_ticket_model_runtime_rejects_even_callable_sender_overrides(self):
        sender = Mock()
        with self.assertRaisesRegex(TypeError, "ticket_model_send_for_testing"):
            runtime = TaskRuntime(":memory:", ticket_model_send_for_testing=sender)
            runtime.close()
        sender.assert_not_called()

    def test_ticket_model_server_rejects_sender_configuration(self):
        sender = Mock()
        for option in ("ticket_model_send_for_testing", "ticket_model_send"):
            with self.subTest(option=option), self.assertRaises(TypeError):
                create_server(self.server.runtime, **{option: sender})
        with self.assertRaisesRegex(ValueError, "已有运行时请在初始化时配置工单真实 transport"):
            create_server(self.server.runtime, ticket_live_send=sender)
        sender.assert_not_called()

    def test_ticket_model_headers_and_environment_cannot_change_simulation(self):
        self.enterContext(patch.dict("os.environ", {"TICKET_MODEL_MODE": "live", "TICKET_LIVE": "1"}))
        blocked = self.enterContext(patch("engine.ticket_model.send_once"))
        sender = self.enterContext(patch("engine.task_runtime.ticket_model_response", wraps=ticket_model_response))
        _, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        _, _, preview = self.json_request("POST", endpoint + "/preview",
                                          {"requirement": "把标题改为「接线回归」"})
        status, _, content = self.request("POST", endpoint + "/submit", {"requestId": preview["id"]},
                                         headers={"X-Ticket-Mode": "live", "X-Ticket-Sender": "deepseek"})
        proposal = json.loads(content)
        blocked.assert_not_called()
        self.assertEqual(status, 200)
        self.assertEqual((proposal["mode"], proposal["status"]), ("simulated", "ready"))
        self.assertEqual(proposal["spec"]["page"]["title"], "接线回归")
        sender.assert_called_once_with(preview["payload"])
        self.assertEqual(self.json_request("POST", endpoint + "/submit",
                                           {"requestId": preview["id"], "mode": "live"})[0], 400)

    def test_ticket_model_simulator_failures_are_single_shot_and_never_saved(self):
        def multiple_calls(payload):
            reply = ticket_model_response(payload)
            reply["output"].append(reply["output"][0].copy())
            return reply

        sender = self.enterContext(patch("engine.task_runtime.ticket_model_response"))
        runtime = self.server.runtime
        for case, failure, error, usage in (
            ("timeout", TimeoutError("private"), (502, "usage_unknown"), None),
            ("missing usage", lambda _: {"status": "completed"}, (502, "usage_unknown"), None),
            ("invalid response", lambda _: "invalid", (502, "usage_unknown"), None),
            ("two calls", multiple_calls, (400, "invalid_request"), {"inputTokens": 31, "outputTokens": 7}),
        ):
            with self.subTest(case=case):
                sender.reset_mock()
                sender.side_effect = failure
                _, run = self.create_ticket_run()
                endpoint = f"/runs/{run['id']}/ticket-model"
                preview = self.json_request("POST", endpoint + "/preview",
                                            {"requirement": "把标题改为「失败不得保存」"})[2]
                request = {"requestId": preview["id"]}
                status, _, result = self.json_request("POST", endpoint + "/submit", request)
                self.assertEqual((status, result["error"]["code"]), error)
                self.assertNotIn("private", result["error"]["message"])
                if case == "two calls":
                    self.assertIn("仅允许一次工具调用", result["error"]["message"])
                self.assertEqual(self.json_request("POST", endpoint + "/submit", request)[0], 409)
                self.assertEqual(self.json_request("POST", endpoint + "/confirm", request)[0], 409)
                self.assertEqual(self.json_request("GET", f"/projects/{run['projectId']}/page-specs")[2], [])
                sender.assert_called_once_with(preview["payload"])
                attempt = runtime.connection.execute(
                    "SELECT usage_json, proposal_json FROM ticket_model_attempts WHERE request_id = ?",
                    (preview["id"],),
                ).fetchone()
                self.assertIsNone(attempt["proposal_json"])
                if usage is None:
                    self.assertIsNone(attempt["usage_json"])
                else:
                    self.assertEqual(json.loads(attempt["usage_json"]), usage)

    def test_ticket_model_cannot_select_the_layout_transport_or_override_the_sender(self):
        self.close_server()
        layout, terminal = Mock(), Mock()
        self.start_server(live_send=layout, terminal_confirm=terminal)
        transport = self.enterContext(patch("engine.ticket_model.deepseek_ticket_transport"))
        send = self.enterContext(patch("engine.ticket_model.send_once"))
        simulate = self.enterContext(patch("engine.task_runtime.ticket_model_response", wraps=ticket_model_response))
        _, run = self.create_ticket_run()
        endpoint = f"/api/runs/{run['id']}/ticket-model"
        requirement = {"requirement": "把标题改为「晨班工单」"}
        preview = self.json_request("POST", endpoint + "/preview", requirement)[2]
        request = {"requestId": preview["id"]}
        for extra in ({"mode": "live"}, {"sender": "live"}, {"ticket_model_send_for_testing": "mock"}, {"payload": {}}):
            with self.subTest(extra=extra):
                self.assertEqual(self.json_request("POST", endpoint + "/preview", {**requirement, **extra})[0], 400)
                self.assertEqual(self.json_request("POST", endpoint + "/submit", {**request, **extra})[0], 400)
        self.assertEqual(self.json_request("POST", endpoint + "/submit?mode=live", request)[0], 400)
        self.assertEqual(self.json_request("POST", endpoint + "/dismiss", request)[0], 200)
        self.assertEqual(self.json_request("POST", endpoint + "/submit", request)[0], 404)
        simulate.assert_not_called()
        fresh = self.json_request("POST", endpoint + "/preview", requirement)[2]
        status, _, result = self.json_request("POST", endpoint + "/submit", {"requestId": fresh["id"]})
        self.assertEqual((status, result["mode"], result["status"]), (200, "simulated", "ready"))
        simulate.assert_called_once_with(fresh["payload"])
        for blocked in (layout, terminal, transport, send):
            blocked.assert_not_called()

    def test_ticket_offline_approval_cannot_enable_a_live_submit(self):
        from dataclasses import asdict
        from engine.ticket_model import OfflineTicketApproval

        _, run = self.create_ticket_run()
        endpoint = f"/api/runs/{run['id']}/ticket-model"
        with patch("engine.ticket_model.send_once") as send, \
                patch("engine.ticket_model.deepseek_ticket_transport") as transport, \
                patch("engine.task_runtime.ticket_model_response", wraps=ticket_model_response) as local:
            preview = self.json_request("POST", endpoint + "/preview", {"requirement": "把标题改为「晨班工单」"})[2]
            approval = asdict(OfflineTicketApproval.review(preview))
            request = {"requestId": preview["id"]}
            for extra in ({"approval": approval}, {"realCallAllowed": True},
                          {"requestSha256": approval["request_sha256"]}, {"calls": 1}):
                self.assertEqual(self.json_request("POST", endpoint + "/submit", {**request, **extra})[0], 400)
            local.assert_not_called()
            status, _, result = self.json_request("POST", endpoint + "/submit", request)
            self.assertEqual((status, result["mode"]), (200, "simulated"))
            local.assert_called_once_with(preview["payload"])
            transport.assert_not_called()
            send.assert_not_called()

    def test_ticket_refusal_retains_one_redacted_attempt_across_restart(self):
        _, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        preview = self.json_request("POST", endpoint + "/preview", {"requirement": "把标题改为「晨班工单」"})[2]
        reply = ticket_model_response(preview["payload"])
        reply["output"] = [{"type": "function_call", "name": "unsupported", "arguments": "{}"}]
        reply["provider_trace"] = "private-trace"
        request = {"requestId": preview["id"]}
        with patch("engine.task_runtime.ticket_model_response", return_value=reply) as local:
            status, _, result = self.json_request("POST", endpoint + "/submit", request)
            self.assertEqual((status, result["status"], result["spec"]), (200, "rejected", None))
            self.assertNotIn("private-trace", str(result))
            self.close_server()
            self.start_server()
            for action in ("submit", "confirm"):
                self.assertEqual(self.json_request("POST", endpoint + "/" + action, request)[0], 409)
            local.assert_called_once_with(preview["payload"])
        rows = self.server.runtime.connection.execute(
            "SELECT usage_json, proposal_json, charge FROM ticket_model_attempts WHERE request_id = ?",
            (preview["id"],),
        ).fetchall()
        self.assertEqual(len(rows), 1)
        usage, proposal, charge = rows[0]
        self.assertEqual(json.loads(usage), {"inputTokens": 31, "outputTokens": 7})
        self.assertEqual(charge, 31 * 2 + 7 * 8)
        self.assertEqual(json.loads(proposal), {"mode": "simulated", "requestId": preview["id"],
                                                "status": "rejected", "spec": None, "question": None})

    def test_ticket_model_unknown_usage_is_not_retried_or_treated_as_zero(self):
        _, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        for failure in (TimeoutError(), {"status": "completed"}):
            with self.subTest(failure=failure):
                if not isinstance(failure, TimeoutError):
                    _, run = self.create_ticket_run()
                    endpoint = f"/runs/{run['id']}/ticket-model"
                _, _, preview = self.json_request("POST", endpoint + "/preview", {"requirement": "改标题"})
                options = {"side_effect": failure} if isinstance(failure, TimeoutError) else {"return_value": failure}
                with patch("engine.task_runtime.ticket_model_response", **options) as send:
                    status, _, result = self.json_request("POST", endpoint + "/submit", {"requestId": preview["id"]})
                    self.assertEqual(status, 502)
                    self.assertEqual(result["error"]["code"], "usage_unknown")
                    send.assert_called_once_with(preview["payload"])
                    _, _, new_preview = self.json_request("POST", endpoint + "/preview", {"requirement": "改标题"})
                    self.assertEqual(self.json_request("POST", endpoint + "/submit", {"requestId": new_preview["id"]})[0], 422)
                    self.assertEqual(send.call_count, 1)

    def test_ticket_model_quota_and_expiry_are_checked_before_simulation(self):
        _, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        payload = {"requirement": "标题"}
        _, _, expired = self.json_request("POST", endpoint + "/preview", payload)
        with patch("engine.ticket_model.time") as clock, patch("engine.task_runtime.ticket_model_response") as send:
            clock.time.return_value = expired["expiresAt"]
            self.assertEqual(self.json_request("POST", endpoint + "/submit", {"requestId": expired["id"]})[0], 409)
            send.assert_not_called()
        for _ in range(5):
            _, _, preview = self.json_request("POST", endpoint + "/preview", payload)
            self.assertEqual(self.json_request("POST", endpoint + "/submit", {"requestId": preview["id"]})[0], 200)
        _, _, preview = self.json_request("POST", endpoint + "/preview", payload)
        with patch("engine.task_runtime.ticket_model_response") as send:
            self.assertEqual(self.json_request("POST", endpoint + "/submit", {"requestId": preview["id"]})[0], 422)
            send.assert_not_called()

    def test_ticket_model_interrupted_reservation_remains_unsettled_after_restart(self):
        _, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        requirement = {"requirement": "把标题改为「中断测试」"}
        preview = self.json_request("POST", endpoint + "/preview", requirement)[2]
        request = {"requestId": preview["id"]}
        runtime = self.server.runtime
        runtime.ticket_models.reserve(run["id"], preview["id"], preview["sourceHash"])
        self.close_server()
        self.start_server()
        with patch("engine.task_runtime.ticket_model_response") as send:
            self.assertEqual(self.json_request("POST", endpoint + "/submit", request)[0], 409)
            self.assertEqual(self.json_request("POST", endpoint + "/confirm", request)[0], 409)
            renewed = self.json_request("POST", endpoint + "/preview", requirement)[2]
            self.assertEqual(self.json_request("POST", endpoint + "/submit", {"requestId": renewed["id"]})[0], 422)
            _, other = self.create_ticket_run()
            other_endpoint = f"/runs/{other['id']}/ticket-model"
            for action in ("submit", "confirm", "dismiss"):
                self.assertEqual(self.json_request("POST", f"{other_endpoint}/{action}", request)[0], 404)
            send.assert_not_called()

    def test_ticket_review_receipt_binds_simulated_result_without_redispatch(self):
        project, run = self.create_ticket_run()
        url = f"/runs/{run['id']}/ticket-model"
        versions = f"/projects/{project['id']}/page-specs"
        requirement = {"requirement": "标题改为「模拟审阅」"}
        request = {"requestId": self.json_request("POST", url + "/preview", requirement)[2]["id"]}
        proposal = self.json_request("POST", url + "/submit", request)[2]
        offline = self.json_request("POST", f"/runs/{run['id']}/page-spec-proposal", requirement)[2]
        review = proposal["review"]
        self.assertEqual(review["baseRevisionId"], run["activeRevision"]["id"])
        self.assertEqual(proposal["changes"], offline["changes"])
        wrong = {**request, "review": offline["review"]}
        self.assertEqual(self.json_request("POST", url + "/confirm", wrong)[0], 409)
        self.assertEqual(self.json_request("GET", versions)[2], [])
        self.close_server()
        self.start_server()
        with patch("engine.task_runtime.ticket_model_response") as send:
            body = {**request, "review": review}
            status, _, saved = self.json_request("POST", url + "/confirm", body)
            self.assertEqual(status, 200)
            self.assertEqual(saved["spec"], proposal["spec"])
            self.assertEqual(self.json_request("POST", url + "/confirm", body)[2], saved)
            self.assertEqual(self.json_request("POST", url + "/confirm", wrong)[0], 409)
            self.assertEqual(self.json_request("GET", versions)[2], [saved])
            send.assert_not_called()

    def test_ticket_model_confirm_uses_server_proposal_once_after_restart(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        requirement = "把标题改为「模拟确认工单」"
        ready = self.json_request("POST", endpoint + "/preview", {"requirement": requirement})[2]
        request = {"requestId": ready["id"]}
        self.assertEqual(self.json_request("POST", endpoint + "/confirm", request)[0], 409)
        candidate = self.json_request("POST", endpoint + "/submit", request)[2]
        self.assertEqual(self.json_request("POST", endpoint + "/confirm", {**request, "spec": ticket_spec()})[0], 400)
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [])
        self.close_server()
        self.start_server()
        with patch("engine.task_runtime.ticket_model_response") as send:
            status, _, saved = self.json_request("POST", endpoint + "/confirm", request)
            self.assertEqual(status, 200)
            self.assertEqual(saved["spec"], candidate["spec"])
            self.assertEqual(saved["requirement"], requirement)
            self.assertEqual(self.json_request("POST", endpoint + "/confirm", request)[2], saved)
            send.assert_not_called()
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [saved])

        preview = self.json_request("POST", endpoint + "/preview", {
            "baseId": saved["id"], "requirement": "将说明改为「跟踪后续」",
        })[2]
        self.assertEqual(json.loads(preview["payload"]["input"])["currentCopy"]["title"], "模拟确认工单")
        child_request = {"requestId": preview["id"]}
        result = self.json_request("POST", endpoint + "/submit", child_request)[2]
        self.assertEqual(result["spec"]["page"]["title"], "模拟确认工单")
        self.assertEqual(result["spec"]["page"]["description"], "跟踪后续")
        child = self.json_request("POST", endpoint + "/confirm", child_request)[2]
        self.assertEqual(child["parentId"], saved["id"])
        self.assertEqual(child["spec"], result["spec"])

    def test_ticket_trial_review_and_confirm_imported_samples_one_at_a_time(self):
        from evals.ticket_trial_import import replay_fixture

        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        versions = f"/projects/{project['id']}/page-specs"
        parent, base = None, ticket_spec()
        with patch("engine.task_runtime.ticket_model_response", side_effect=replay_fixture) as replay:
            for index, (requirement, field, text) in enumerate((
                ("标题改为「冬季值守」", "title", "冬季值守"),
                ("处理记录标签改为「值守笔记」", "reasonLabel", "值守笔记"),
            )):
                body = {"requirement": requirement}
                if parent is not None:
                    body["baseId"] = parent
                status, _, preview = self.json_request("POST", endpoint + "/preview", body)
                self.assertEqual(status, 201, preview)
                request = {"requestId": preview["id"]}
                status, _, proposal = self.json_request("POST", endpoint + "/submit", request)
                self.assertEqual(status, 200, proposal)
                self.assertEqual(proposal["usage"], {"inputTokens": 32, "outputTokens": 15})
                expected = {**base, "page": {**base["page"], field: text}}
                self.assertEqual(proposal["spec"], expected)
                self.assertEqual(len(self.json_request("GET", versions)[2]), index)
                status, _, saved = self.json_request("POST", endpoint + "/confirm", request)
                self.assertEqual(status, 200, saved)
                self.assertEqual(saved["parentId"], parent)
                self.assertEqual(saved["spec"], expected)
                self.assertEqual(replay.call_count, index + 1)
                parent, base = saved["id"], saved["spec"]
        self.assertEqual(len(self.json_request("GET", versions)[2]), 2)

    def test_ticket_model_non_ready_and_superseded_requests_cannot_be_confirmed(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        for requirement, expected in [("改一下标题", "clarification_required"), ("增加关闭按钮", "rejected")]:
            request_id = self.json_request("POST", endpoint + "/preview", {"requirement": requirement})[2]["id"]
            request = {"requestId": request_id}
            self.assertEqual(self.json_request("POST", endpoint + "/submit", request)[2]["status"], expected)
            self.assertEqual(self.json_request("POST", endpoint + "/confirm", request)[0], 409)
        request_id = self.json_request("POST", endpoint + "/preview", {"requirement": "把标题改为「待弃用」"})[2]["id"]
        request = {"requestId": request_id}
        self.assertEqual(self.json_request("POST", endpoint + "/submit", request)[2]["status"], "ready")
        self.assertEqual(self.json_request("POST", endpoint + "/dismiss", request)[0], 200)
        self.assertEqual(self.json_request("POST", endpoint + "/confirm", request)[0], 409)
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [])

    def test_ticket_model_stale_proposal_cannot_overwrite_new_offline_version(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        offline = f"/runs/{run['id']}/page-spec-proposal"
        pending = self.json_request("POST", endpoint + "/preview", {"requirement": "把标题改为「旧基准提案」"})[2]
        request = {"requestId": pending["id"]}
        self.assertEqual(self.json_request("POST", endpoint + "/submit", request)[2]["status"], "ready")
        requirement = {"requirement": "把标题改为「先确认版本」"}
        spec = self.json_request("POST", offline, requirement)[2]["spec"]
        saved = self.json_request("POST", offline + "/confirm", {**requirement, "spec": spec})[2]
        self.assertEqual(self.json_request("POST", endpoint + "/confirm", request)[0], 409)
        self.assertEqual(self.json_request("POST", endpoint + "/preview", requirement)[0], 409)
        child = self.json_request("POST", endpoint + "/preview", {
            "baseId": saved["id"], "requirement": "把说明改为「恢复前预览」",
        })[2]
        status, _, restored = self.json_request("POST", f"/page-specs/{saved['id']}/restore", {"projectId": project["id"]})
        self.assertEqual(status, 201)
        self.assertNotEqual(saved["id"], restored["id"])
        with patch("engine.task_runtime.ticket_model_response") as send:
            self.assertEqual(self.json_request("POST", endpoint + "/submit", {"requestId": child["id"]})[0], 409)
            send.assert_not_called()
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [saved, restored])

    def test_ticket_confirmation_is_idempotent_under_concurrent_requests(self):
        from concurrent.futures import ThreadPoolExecutor

        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        preview = self.json_request("POST", endpoint + "/preview", {
            "requirement": "把标题改为「并发确认」",
        })[2]
        proposal = self.json_request("POST", endpoint + "/submit", {
            "requestId": preview["id"],
        })[2]
        runtime = self.server.runtime
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(runtime.confirm_ticket_model, run["id"], preview["id"],
                            review=proposal["review"])
                for _ in range(2)
            ]
            saved = [future.result() for future in futures]
        self.assertEqual(saved[0], saved[1])
        self.assertEqual(self.json_request(
            "GET", f"/projects/{project['id']}/page-specs"
        )[2], [saved[0]])

    def test_restored_version_invalidates_old_review_and_requires_new_proposal(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model"
        preview = self.json_request("POST", endpoint + "/preview", {
            "requirement": "把标题改为「旧提案」",
        })[2]
        proposal = self.json_request("POST", endpoint + "/submit", {
            "requestId": preview["id"],
        })[2]
        first = self.json_request("POST", endpoint + "/confirm", {
            "requestId": preview["id"], "review": proposal["review"],
        })[2]
        restored = self.json_request("POST", f"/page-specs/{first['id']}/restore", {
            "projectId": project["id"],
        })[2]
        self.assertNotEqual(first["id"], restored["id"])
        status, _, replayed = self.json_request("POST", endpoint + "/confirm", {
            "requestId": preview["id"], "review": proposal["review"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(replayed, first)
        self.assertEqual(self.json_request(
            "GET", f"/projects/{project['id']}/page-specs"
        )[2], [first, restored])
        self.assertEqual(self.json_request("POST", endpoint + "/preview", {
            "baseId": first["id"], "requirement": "把说明改为「恢复后提案」",
        })[0], 409)
        fresh = self.json_request("POST", endpoint + "/preview", {
            "baseId": restored["id"], "requirement": "把说明改为「恢复后提案」",
        })[2]
        self.assertNotEqual(fresh["id"], preview["id"])

    def test_ticket_display_review_persists_only_confirmed_current_settings(self):
        project, run = self.create_ticket_run()
        offline = f"/runs/{run['id']}/page-spec-proposal"
        model = f"/runs/{run['id']}/ticket-model"
        versions = f"/projects/{project['id']}/page-specs"
        requirement = {"requirement": "列表改为紧凑，突出处理记录"}
        draft = self.json_request("POST", offline, requirement)[2]
        self.assertEqual([item["field"] for item in draft["changes"]], ["listDensity", "reasonEmphasis"])
        request = {"requestId": self.json_request("POST", model + "/preview", requirement)[2]["id"]}
        simulated = self.json_request("POST", model + "/submit", request)[2]
        self.assertEqual(simulated["changes"], draft["changes"])
        self.assertEqual(self.json_request("POST", model + "/dismiss", request)[0], 200)
        self.assertEqual(self.json_request("POST", model + "/confirm", {**request, "review": simulated["review"]})[0], 409)
        body = {**requirement, "spec": draft["spec"], "review": draft["review"]}
        other_req = {"requirement": "列表改为紧凑"}
        other = self.json_request("POST", offline, other_req)[2]
        self.assertEqual(self.json_request("POST", offline + "/confirm", {
            **other_req, "spec": other["spec"], "review": draft["review"],
        })[0], 409)
        self.assertEqual(self.json_request("GET", versions)[2], [])
        status, _, saved = self.json_request("POST", offline + "/confirm", body)
        self.assertEqual(status, 200)
        self.assertEqual(saved["spec"], draft["spec"])
        self.assertEqual(self.json_request("POST", offline + "/confirm", body)[2], saved)
        self.assertEqual(self.json_request("POST", offline, requirement)[0], 409)
        self.assertEqual(self.json_request("POST", offline + "/confirm", {
            **other_req, "spec": other["spec"], "review": other["review"],
        })[0], 409)
        self.close_server()
        self.start_server()
        self.assertEqual(self.json_request("GET", versions)[2], [saved])
        reset = {"baseId": saved["id"], "requirement": "列表改为标准；处理记录恢复普通"}
        next_request = {"requestId": self.json_request("POST", model + "/preview", reset)[2]["id"]}
        next_result = self.json_request("POST", model + "/submit", next_request)[2]
        self.assertEqual(next_result["spec"], ticket_spec())
        status, _, child = self.json_request("POST", model + "/confirm", {
            **next_request, "review": next_result["review"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(child["parentId"], saved["id"])

    def test_ticket_review_receipt_binds_offline_requirement_and_diff(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/page-spec-proposal"
        original = {"requirement": "标题改为「值班工单」"}
        proposal = self.json_request("POST", endpoint, original)[2]
        review = proposal["review"]
        self.assertEqual(review["baseRevisionId"], run["activeRevision"]["id"])
        body = {**original, "spec": proposal["spec"], "review": review}
        other = self.json_request("POST", endpoint, {"requirement": "标题改为「另一个标题」"})[2]
        for invalid in (
            {**body, "requirement": "标题设为「值班工单」"},
            {**body, "requirement": "标题改为「另一个标题」", "spec": other["spec"]},
            {**body, "review": {**review, "baseRevisionId": "other"}},
            {**body, "review": {}},
        ):
            self.assertEqual(self.json_request("POST", endpoint + "/confirm", invalid)[0], 409)
        versions = f"/projects/{project['id']}/page-specs"
        self.assertEqual(self.json_request("GET", versions)[2], [])
        status, _, saved = self.json_request("POST", endpoint + "/confirm", body)
        self.assertEqual(status, 200)
        self.assertEqual(self.json_request("POST", endpoint + "/confirm", body)[2], saved)
        self.assertEqual(self.json_request("GET", versions)[2], [saved])

    def test_offline_ticket_confirmation_validates_review_and_deduplicates_after_restart(self):
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/page-spec-proposal"
        instruction = {"requirement": "把标题改为「值班工单」"}
        proposal = self.json_request("POST", endpoint, instruction)[2]
        body = {**instruction, "spec": proposal["spec"]}
        confirm = endpoint + "/confirm"
        for invalid in [{**body, "spec": ticket_spec()}, {**body, "requirement": "增加关闭工单按钮"},
                        {**body, "requirement": "改一下标题"}]:
            self.assertEqual(self.json_request("POST", confirm, invalid)[0], 409)
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [])
        status, _, version = self.json_request("POST", confirm, body)
        self.assertEqual(status, 200)
        self.assertEqual(version["spec"], proposal["spec"])
        self.close_server()
        self.start_server()
        self.assertEqual(self.json_request("POST", confirm, body)[2], version)
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [version])
        edit = {"requirement": "将页面说明改为「仅查看工单」", "baseId": version["id"]}
        edited = self.json_request("POST", endpoint, edit)[2]
        child = self.json_request("POST", confirm, {**edit, "spec": edited["spec"]})[2]
        self.assertEqual(child["parentId"], version["id"])
        self.assertEqual(child["spec"]["page"]["title"], "值班工单")
        self.assertEqual(child["spec"]["page"]["description"], "仅查看工单")

    def confirmed_ticket_export(self):
        project, run = self.create_ticket_run()
        proposal_url = f"/runs/{run['id']}/page-spec-proposal"
        instruction = {"requirement": "把标题改为「值班工单」；将页面说明改为「跟进进度」；将处理记录标签设为「处置说明」"}
        spec = self.json_request("POST", proposal_url, instruction)[2]["spec"]
        version = self.json_request("POST", proposal_url + "/confirm", {**instruction, "spec": spec})[2]
        project_hash = ticket_project_hash(ticket_project_files(spec))
        build = self.server.runtime._build_runner = Mock()
        build.build_ticket.return_value = {"result": "passed", "projectHash": project_hash}
        self.server.runtime._page_spec_browser_runner = Mock(return_value={"result": "passed", "projectHash": project_hash})
        endpoint = f"/page-specs/{version['id']}"
        report = self.json_request("POST", endpoint + "/check", {})[2]
        return endpoint, version, {"runId": run["id"], "checkId": report["id"]}

    def test_simulated_model_to_confirm_check_and_export_is_explicitly_sequenced(self):
        project, run = self.create_ticket_run()
        model = f"/runs/{run['id']}/ticket-model"
        preview = self.json_request("POST", model + "/preview",
                                    {"requirement": "把标题改为「交付工单」"})[2]
        proposal = self.json_request("POST", model + "/submit",
                                     {"requestId": preview["id"]})[2]
        self.assertEqual(proposal["mode"], "simulated")
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [])
        version = self.json_request("POST", model + "/confirm", {
            "requestId": preview["id"], "review": proposal["review"],
        })[2]
        project_hash = ticket_project_hash(ticket_project_files(version["spec"]))
        build = self.server.runtime._build_runner = Mock()
        build.build_ticket.return_value = {"result": "passed", "projectHash": project_hash}
        self.server.runtime._page_spec_browser_runner = Mock(
            return_value={"result": "passed", "projectHash": project_hash})
        checked = self.json_request("POST", f"/page-specs/{version['id']}/check", {})[2]
        self.assertEqual(checked["result"], "passed")
        status, headers, body = self.request("POST", f"/page-specs/{version['id']}/export", {
            "runId": run["id"], "checkId": checked["id"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/zip")
        with ZipFile(io.BytesIO(body)) as archive:
            files = {name: archive.read(name).decode() for name in archive.namelist()}
        self.assertEqual(files, ticket_project_files(version["spec"]))

    def test_page_spec_export_unpacks_exactly_the_checked_project(self):
        endpoint, version, request = self.confirmed_ticket_export()
        status, headers, body = self.request("POST", endpoint + "/export", request)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/zip")
        self.assertIn(version["id"], headers["Content-Disposition"])
        with ZipFile(io.BytesIO(body)) as archive:
            files = {name: archive.read(name).decode() for name in archive.namelist()}
        self.assertEqual(files, ticket_project_files(version["spec"]))
        for copy in ["值班工单", "跟进进度", "处置说明"]:
            self.assertIn(copy, files["src/App.vue"])
        self.assertNotIn(version["requirement"], "".join(files.values()))

    def test_page_spec_export_rejects_unconfirmed_unchecked_and_cross_version_requests(self):
        endpoint, version, request = self.confirmed_ticket_export()
        self.assertEqual(self.request("POST", "/page-specs/not-confirmed/export", request)[0], 404)
        self.assertEqual(self.request("POST", endpoint + "/export", {**request, "spec": version["spec"]})[0], 400)
        other_project, other_run = self.create_ticket_run()
        self.assertNotEqual(other_project["id"], version["projectId"])
        self.assertEqual(self.request("POST", endpoint + "/export", {**request, "runId": other_run["id"]})[0], 404)
        restored = self.json_request("POST", endpoint + "/restore", {"projectId": version["projectId"]})[2]
        child = f"/page-specs/{restored['id']}"
        self.assertEqual(self.request("POST", child + "/export", request)[0], 409)
        child_check = self.json_request("POST", child + "/check", {})[2]
        self.assertEqual(child_check["sourceHash"], version["sourceHash"])
        self.assertEqual(self.request("POST", child + "/export", request)[0], 409)
        self.assertEqual(self.request("POST", child + "/export", {**request, "checkId": child_check["id"]})[0], 200)

    def test_page_spec_export_cannot_reuse_version_from_another_run_in_same_project(self):
        endpoint, version, request = self.confirmed_ticket_export()
        original = self.json_request("GET", f"/runs/{request['runId']}")[2]
        run = self.json_request("POST", f"/projects/{version['projectId']}/runs", {
            "contractId": original["contractId"], "requirement": "新任务", "requestKey": "second", "mode": "fixed",
        })[2]
        decision = run["pendingDecision"]
        self.json_request("POST", f"/runs/{run['id']}/decisions", {
            "decisionId": decision["id"], "version": decision["version"], "choice": "B",
        })
        self.assertEqual(self.request("POST", endpoint + "/export", {**request, "runId": run["id"]})[0], 409)
        proposal_url = f"/runs/{run['id']}/page-spec-proposal"
        instruction = {"requirement": version["requirement"]}
        self.assertEqual(self.request("POST", proposal_url, {**instruction, "baseId": version["id"]})[0], 409)
        second = self.json_request("POST", proposal_url + "/confirm", {**instruction, "spec": version["spec"]})[2]
        self.assertNotEqual(second["id"], version["id"])
        self.assertEqual(second["runId"], run["id"])
        self.assertEqual(self.json_request("GET", f"/page-specs/{second['id']}/checks")[2], [])

    def test_page_spec_export_blocks_failed_and_superseded_checks(self):
        endpoint, _, request = self.confirmed_ticket_export()
        runtime = self.server.runtime
        for stage, result in [("browser", "failed"), ("browser", "blocked"), ("build", "failed"), ("build", "blocked")]:
            with self.subTest(stage=stage, result=result):
                runner = runtime._build_runner.build_ticket if stage == "build" else runtime._page_spec_browser_runner
                runner.return_value = {"result": result, "stage": stage}
                latest = self.json_request("POST", endpoint + "/check", {})[2]
                self.assertEqual(latest["result"], result)
                for check_id in [request["checkId"], latest["id"]]:
                    status, headers, _ = self.request("POST", endpoint + "/export", {**request, "checkId": check_id})
                    self.assertEqual(status, 409)
                    self.assertNotIn("Content-Disposition", headers)

    def test_page_spec_export_requires_current_suite_spec_and_both_project_hashes(self):
        endpoint, _, request = self.confirmed_ticket_export()
        runtime = self.server.runtime
        check = runtime.page_spec_check(request["checkId"])
        with patch("engine.task_runtime.ticket_project_files", return_value={"src/App.vue": "changed"}):
            self.assertEqual(self.request("POST", endpoint + "/export", request)[0], 409)
        for field, value in [
            ("suiteVersion", "old-suite"), ("versionId", "other"), ("sourceHash", "old-source"),
            ("build", {**check["build"], "projectHash": "old-build"}),
            ("browser", {**check["browser"], "projectHash": "old-browser"}),
            ("browser", None), ("id", "unrelated"),
        ]:
            with self.subTest(field=field), runtime.connection:
                runtime.connection.execute("UPDATE page_spec_checks SET report_json = ? WHERE id = ?",
                                           (json.dumps({**check, field: value}), check["id"]))
                self.assertEqual(self.request("POST", endpoint + "/export", request)[0], 409)

    def test_page_spec_restore_keeps_original_history_and_requires_fresh_check(self):
        project, _ = self.create_ticket_run()
        versions = f"/projects/{project['id']}/page-specs"
        original = self.json_request("POST", versions, {"requirement": "基础工单", "spec": ticket_spec()})[2]
        endpoint = f"/page-specs/{original['id']}"
        check = self.json_request("POST", endpoint + "/check", {})[2]
        other = self.json_request("POST", "/projects", {"name": "其他任务"})[2]
        self.assertEqual(self.json_request("POST", endpoint + "/restore", {"projectId": other["id"]})[0], 404)
        status, _, restored = self.json_request("POST", endpoint + "/restore", {"projectId": project["id"]})
        self.assertEqual(status, 201)
        self.assertEqual(restored["parentId"], original["id"])
        self.assertEqual(restored["spec"], original["spec"])
        self.assertNotEqual(restored["id"], original["id"])
        self.assertEqual(self.json_request("GET", versions)[2], [original, restored])
        self.assertEqual(self.json_request("GET", endpoint + "/checks")[2], [check])
        self.assertEqual(self.json_request("GET", f"/page-specs/{restored['id']}/checks")[2], [])

    def test_page_spec_revision_api_creates_only_safe_text_child_versions(self):
        project = self.json_request("POST", "/projects", {"name": "自然语言工单"})[2]
        spec = ticket_spec()
        spec["page"].update(description="仅查看工单", reasonLabel="处置说明")
        version = self.json_request("POST", f"/projects/{project['id']}/page-specs", {
            "requirement": "原始需求", "spec": spec,
        })[2]
        build = Mock()
        build.build_ticket.return_value = {"result": "passed", "projectHash": ticket_project_hash(ticket_project_files(spec))}
        self.server.runtime._build_runner = build
        self.server.runtime._page_spec_browser_runner = Mock(return_value={"result": "failed", "stage": "browser"})
        self.json_request("POST", f"/page-specs/{version['id']}/check", {})
        status, _, revised = self.json_request("POST", f"/page-specs/{version['id']}/revisions", {
            "projectId": project["id"], "patch": {"title": "值班工单"},
        })
        self.assertEqual(status, 201)
        self.assertEqual(revised["parentId"], version["id"])
        self.assertEqual(revised["spec"]["page"]["title"], "值班工单")
        self.assertEqual(revised["spec"]["page"]["description"], "仅查看工单")
        self.assertEqual(revised["spec"]["page"]["reasonLabel"], "处置说明")
        self.assertEqual(revised["spec"]["api"], version["spec"]["api"])
        self.assertEqual(self.json_request("GET", f"/page-specs/{version['id']}")[2], version)

        status, _, rejected = self.json_request("POST", f"/page-specs/{version['id']}/revisions", {
            "projectId": project["id"], "patch": {"api": {"listPath": "/write"}},
        })
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"]["code"], "invalid_request")

    def test_page_spec_api_rejects_untrusted_spec_and_failed_build_never_runs_browser(self):
        project = self.json_request("POST", "/projects", {"name": "自然语言工单"})[2]
        spec = ticket_spec()
        spec["api"]["listPath"] = "https://example.invalid/tickets"
        status, _, rejected = self.json_request("POST", f"/projects/{project['id']}/page-specs", {
            "requirement": "外部 API", "spec": spec,
        })
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"]["code"], "invalid_request")
        self.assertEqual(self.json_request("GET", f"/projects/{project['id']}/page-specs")[2], [])

        spec = ticket_spec()
        version = self.json_request("POST", f"/projects/{project['id']}/page-specs", {
            "requirement": "安全的展示需求", "spec": spec,
        })[2]
        build = Mock()
        build.build_ticket.return_value = {"result": "failed", "stage": "typecheck"}
        browser = Mock()
        self.server.runtime._build_runner = build
        self.server.runtime._page_spec_browser_runner = browser
        status, _, check = self.json_request("POST", f"/page-specs/{version['id']}/check", {})
        self.assertEqual(status, 201)
        self.assertEqual((check["result"], check["stage"]), ("failed", "build"))
        browser.assert_not_called()

    def test_contract_import_reports_unresolved_mapping_and_accepts_manual_retry(self):
        project = self.json_request("POST", "/projects", {"name": "未决映射测试"})[2]
        document = deepcopy(DOCUMENT)
        document["components"]["schemas"]["DocumentStatus"]["description"] = "文档处理阶段"
        incomplete_mapping = {key: value for key, value in MAPPING.items() if key != "status_labels"}
        endpoint = f"/projects/{project['id']}/contracts"

        status, _, unresolved = self.json_request(
            "POST", endpoint, {"document": document, "mapping": incomplete_mapping}
        )
        self.assertEqual(status, 422)
        self.assertEqual(unresolved["error"]["code"], "unresolved_mapping")
        self.assertEqual([entry["path"] for entry in unresolved["unresolved"]], ["#/mapping/status_labels"])
        self.assertIn("重新提交", unresolved["unresolved"][0]["suggestion"])
        self.assertEqual(unresolved["unresolved"][0]["statusValues"],
                         document["components"]["schemas"]["DocumentStatus"]["enum"])

        labels = {**MAPPING["status_labels"], "READY": "人工确认：已就绪"}
        status, _, contract = self.json_request(
            "POST", endpoint, {"document": document, "mapping": {**incomplete_mapping, "status_labels": labels}}
        )
        self.assertEqual(status, 201)
        self.assertEqual(contract["mapping"]["status_labels"], labels)

    def test_contract_without_status_description_preserves_explicit_labels_in_b(self):
        project = self.json_request("POST", "/projects", {"name": "无状态说明测试"})[2]
        described_document = deepcopy(DOCUMENT)
        described_document["components"]["schemas"]["DocumentStatus"]["description"] = "固定夹具中的状态说明"
        document = deepcopy(described_document)
        status_schema = document["components"]["schemas"]["DocumentStatus"]
        status_schema.pop("description")
        labels = {value: f"人工标签 {index}" for index, value in enumerate(status_schema["enum"], start=1)}
        mapping = {**MAPPING, "status_labels": labels}
        project_path = f"/projects/{project['id']}"

        status, _, baseline = self.json_request(
            "POST", project_path + "/contracts", {"document": described_document, "mapping": mapping}
        )
        self.assertEqual(status, 201)
        status, _, contract = self.json_request(
            "POST", project_path + "/contracts", {"document": document, "mapping": mapping}
        )
        self.assertEqual(status, 201)
        self.assertNotEqual(contract["sourceHash"], baseline["sourceHash"])
        self.assertEqual(contract["mapping"], baseline["mapping"])
        status, _, run = self.json_request(
            "POST", project_path + "/runs",
            {"contractId": contract["id"], "requirement": "使用 B 分栏", "requestKey": "t02-description", "mode": "fixed"},
        )
        self.assertEqual(status, 201)
        status, _, selected = self.json_request(
            "POST", f"/runs/{run['id']}/decisions",
            {"decisionId": "layout-choice", "version": 1, "choice": "B"},
        )
        self.assertEqual(status, 200)
        spec = selected["activeRevision"]["spec"]
        self.assertEqual(spec["layout"], "split")
        self.assertEqual(spec["statusLabels"], labels)
        self.assertEqual(next(item for item in spec["filters"] if item["field"] == "status")["options"],
                         status_schema["enum"])
        self.assertEqual(spec["fieldSources"]["status"], "#/components/schemas/DocumentStatus")
        self.assertEqual(selected["execution"]["modelCalls"], 0)

    def test_contract_import_does_not_infer_missing_status_enum_from_labels(self):
        project = self.json_request("POST", "/projects", {"name": "无状态枚举测试"})[2]
        document = deepcopy(DOCUMENT)
        document["components"]["schemas"]["DocumentStatus"].pop("enum")

        status, _, response = self.json_request(
            "POST", f"/projects/{project['id']}/contracts", {"document": document, "mapping": MAPPING}
        )
        self.assertEqual(status, 422)
        self.assertEqual(response["error"]["code"], "unresolved_mapping")
        self.assertNotIn("statusValues", response["unresolved"][0])
        issue, = response["unresolved"]
        self.assertEqual(issue["path"], "#/mapping/status_options")
        self.assertIn("status_options", issue["message"])
        self.assertIn("重新提交", issue["suggestion"])

    def test_contract_without_status_enum_accepts_explicit_options_on_retry(self):
        project = self.json_request("POST", "/projects", {"name": "人工状态选项测试"})[2]
        project_path = f"/projects/{project['id']}"
        document = deepcopy(DOCUMENT)
        status_schema = document["components"]["schemas"]["DocumentStatus"]
        status_schema.pop("enum")
        status_schema["type"] = "integer"

        status, _, missing = self.json_request(
            "POST", project_path + "/contracts", {"document": document, "mapping": MAPPING}
        )
        self.assertEqual(status, 422)
        self.assertEqual(missing["unresolved"][0]["path"], "#/mapping/status_options")

        options = [{"value": 2, "label": "需复核"}, {"value": 0, "label": "未开始"}]
        status, _, contract = self.json_request(
            "POST", project_path + "/contracts", {"document": document, "mapping": {**MAPPING, "status_options": options}}
        )
        self.assertEqual(status, 201, contract)
        self.assertEqual(contract["mapping"]["status_options"], options)
        query_status = next(item for item in contract["schema"]["operations"]["listDocuments"]["parameters"]
                            if item["name"] == "status")
        self.assertNotIn("enum", query_status["schema"])

        status, _, run = self.json_request(
            "POST", project_path + "/runs",
            {"contractId": contract["id"], "requirement": "使用 B 分栏", "requestKey": "t02-options", "mode": "fixed"},
        )
        self.assertEqual(status, 201)
        status, _, selected = self.json_request(
            "POST", f"/runs/{run['id']}/decisions", {"decisionId": "layout-choice", "version": 1, "choice": "B"},
        )
        self.assertEqual(status, 200)
        spec = selected["activeRevision"]["spec"]
        self.assertEqual(spec["layout"], "split")
        self.assertEqual(spec["statusLabels"], {"0": "未开始", "2": "需复核"})
        self.assertEqual(next(item for item in spec["filters"] if item["field"] == "status")["options"], ["2", "0"])
        self.assertEqual(spec["fieldSources"]["status"], "#/components/schemas/DocumentStatus")
        self.assertEqual(selected["execution"]["modelCalls"], 0)

    def test_contract_without_status_enum_accepts_explicit_string_options_without_legacy_labels(self):
        project = self.json_request("POST", "/projects", {"name": "字符串状态测试"})[2]
        document = deepcopy(DOCUMENT)
        document["components"]["schemas"]["DocumentStatus"].pop("enum")
        mapping = {key: value for key, value in MAPPING.items() if key != "status_labels"}
        options = [{"value": "ARCHIVED", "label": "已归档"}]
        status, _, contract = self.json_request(
            "POST", f"/projects/{project['id']}/contracts", {"document": document, "mapping": {**mapping, "status_options": options}}
        )
        self.assertEqual(status, 201, contract)
        self.assertEqual(contract["mapping"]["status_options"], options)

    def test_contract_import_rejects_invalid_manual_status_options_with_specific_paths(self):
        project = self.json_request("POST", "/projects", {"name": "非法状态选项测试"})[2]
        document = deepcopy(DOCUMENT)
        status_schema = document["components"]["schemas"]["DocumentStatus"]
        status_schema.pop("enum")
        status_schema["type"] = "integer"
        option = {"value": 0, "label": "等待"}
        cases = [
            ([], ""),
            (None, ""),
            ([{"value": 0}], "/0"),
            ([{**option, "value": "0"}], "/0/value"),
            ([{**option, "value": False}], "/0/value"),
            ([{**option, "value": 2**53}], "/0/value"),
            ([option, {**option, "label": "重复"}], "/1/value"),
            ([{**option, "label": "  "}], "/0/label"),
        ]
        string_cases = [([{**option, "value": value}], "/0/value") for value in ("  ", "__proto__")]
        for status_type, typed_cases in (("integer", cases), ("string", string_cases)):
            status_schema["type"] = status_type
            for options, location in typed_cases:
                with self.subTest(status_type=status_type, options=options):
                    status, _, response = self.json_request(
                        "POST", f"/projects/{project['id']}/contracts",
                        {"document": document, "mapping": {**MAPPING, "status_options": options}},
                    )
                    self.assertEqual(status, 422)
                    self.assertEqual(response["error"]["code"], "unresolved_mapping")
                    self.assertEqual(response["unresolved"][0]["path"], f"#/mapping/status_options{location}")

    def test_contract_import_rejects_manual_options_when_status_query_type_differs(self):
        project = self.json_request("POST", "/projects", {"name": "状态查询类型测试"})[2]
        document = deepcopy(DOCUMENT)
        document["components"]["schemas"]["DocumentStatus"].pop("enum")
        parameter = next(item for item in document["paths"]["/api/documents"]["get"]["parameters"]
                         if item["name"] == "status")
        parameter["schema"] = {"type": "integer"}
        status, _, response = self.json_request(
            "POST", f"/projects/{project['id']}/contracts",
            {"document": document, "mapping": {**MAPPING, "status_options": [{"value": "READY", "label": "完成"}]}},
        )
        self.assertEqual(status, 422)
        self.assertEqual(response["error"]["code"], "unresolved_mapping")
        self.assertEqual(response["unresolved"][0]["path"], "#/mapping/filters/1/parameter")

    def test_contract_import_manual_status_options_cannot_override_a_declared_enum(self):
        project = self.json_request("POST", "/projects", {"name": "契约状态枚举优先测试"})[2]
        options = [{"value": "NOT_DECLARED", "label": "未声明"}]
        query_enum_only = deepcopy(DOCUMENT)
        query_enum_only["components"]["schemas"]["DocumentStatus"].pop("enum")
        query_parameter = next(item for item in query_enum_only["paths"]["/api/documents"]["get"]["parameters"]
                               if item["name"] == "status")
        query_parameter["schema"] = {"type": "string", "enum": ["READY"]}
        for scope, document in (("status field", DOCUMENT), ("query parameter", query_enum_only)):
            with self.subTest(scope=scope):
                status, _, response = self.json_request(
                    "POST", f"/projects/{project['id']}/contracts",
                    {"document": document, "mapping": {**MAPPING, "status_options": options}},
                )
                self.assertEqual(status, 422)
                self.assertEqual(response["error"]["code"], "unresolved_mapping")
                self.assertEqual(response["unresolved"][0]["path"], "#/mapping/status_options")
                self.assertIn("override", response["unresolved"][0]["message"])

    def test_contract_import_rejects_external_reference_without_outbound_connection(self):
        project = self.json_request("POST", "/projects", {"name": "外部引用测试"})[2]
        document = deepcopy(DOCUMENT)
        document["components"]["schemas"]["Document"]["properties"]["status"]["$ref"] = (
            "https://example.invalid/DocumentStatus.json"
        )
        original_connect = socket.socket.connect
        original_getaddrinfo = socket.getaddrinfo
        outbound_attempts = []

        def require_loopback(host):
            if host != "127.0.0.1":
                outbound_attempts.append(host)
                raise AssertionError(f"unexpected outbound target: {host}")

        def connect_loopback(sock, address):
            require_loopback(address[0])
            return original_connect(sock, address)

        def resolve_loopback(host, *args, **kwargs):
            require_loopback(host)
            return original_getaddrinfo(host, *args, **kwargs)

        with patch.object(socket.socket, "connect", connect_loopback), patch.object(
            socket, "getaddrinfo", resolve_loopback
        ):
            status, _, response = self.json_request(
                "POST", f"/projects/{project['id']}/contracts", {"document": document, "mapping": MAPPING}
            )

        self.assertEqual(status, 400)
        self.assertEqual(response["error"]["code"], "invalid_request")
        self.assertIn("Only local OpenAPI references are supported at #/paths/", response["error"]["message"])
        self.assertTrue(response["error"]["message"].endswith("/properties/status/$ref"))
        self.assertEqual(outbound_attempts, [])

    def ticket_import_fixture(self):
        fixture = ROOT / "examples/tickets"
        payload = {
            "document": json.loads((fixture / "tickets.openapi.json").read_text(encoding="utf-8")),
            "mapping": json.loads((fixture / "page-mapping.json").read_text(encoding="utf-8")),
        }
        status, _, project = self.json_request("POST", "/projects", {"name": "工单契约评测"})
        self.assertEqual(status, 201)
        return f"/projects/{project['id']}", payload

    def assert_ticket_mapping_retry(self, project, invalid, corrected, pointer):
        status, _, rejected = self.json_request("POST", project + "/contracts", invalid)
        self.assertEqual(status, 422, rejected)
        self.assertEqual(rejected["error"]["code"], "unresolved_mapping")
        issue, = rejected["unresolved"]
        self.assertEqual(issue["path"], pointer)
        self.assertIn("重新提交", issue["suggestion"])
        status, _, contract = self.json_request("POST", project + "/contracts", corrected)
        self.assertEqual(status, 201, contract)
        self.assertEqual(contract["mapping"], corrected["mapping"])
        return contract

    def select_ticket_split_spec(self, project, contract_id):
        status, _, run = self.json_request("POST", project + "/runs", {
            "contractId": contract_id, "requirement": "工单管理，使用 B 分栏", "requestKey": "ticket-contract-api",
        })
        self.assertEqual(status, 201, run)
        status, _, selected = self.json_request("POST", f"/runs/{run['id']}/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.assertEqual(status, 200, selected)
        self.assertEqual(selected["execution"]["modelCalls"], 0)
        spec = selected["activeRevision"]["spec"]
        self.assertEqual((spec["pageId"], spec["layout"]), ("tickets", "split"))
        return spec

    def test_ticket_rejects_records_mapping_to_container_object(self):
        project, corrected = self.ticket_import_fixture()
        invalid = deepcopy(corrected)
        invalid["mapping"]["records_path"] = ["data"]
        contract = self.assert_ticket_mapping_retry(
            project, invalid, corrected, "#/mapping/records_path",
        )
        spec = self.select_ticket_split_spec(project, contract["id"])
        self.assertEqual(spec["pagination"]["recordsPath"], "data.records")

    def test_ticket_rejects_total_mapping_to_records_array(self):
        project, corrected = self.ticket_import_fixture()
        invalid = deepcopy(corrected)
        invalid["mapping"]["total_path"] = ["data", "records"]
        contract = self.assert_ticket_mapping_retry(
            project, invalid, corrected, "#/mapping/total_path",
        )
        spec = self.select_ticket_split_spec(project, contract["id"])
        self.assertEqual(spec["pagination"]["totalPath"], "totalCount")

    def test_ticket_rejects_string_page_size_parameter(self):
        project, corrected = self.ticket_import_fixture()
        invalid = deepcopy(corrected)
        parameters = invalid["document"]["paths"]["/api/tickets"]["get"]["parameters"]
        page_size = next(parameter for parameter in parameters if parameter["name"] == "pageSize")
        page_size["schema"]["type"] = "string"
        contract = self.assert_ticket_mapping_retry(
            project, invalid, corrected, "#/mapping/pagination/size",
        )
        spec = self.select_ticket_split_spec(project, contract["id"])
        self.assertEqual(spec["pagination"]["sizeParameter"], "pageSize")
        self.assertEqual(spec["paginationSources"]["size"], "#/paths/~1api~1tickets/get/parameters/3")

    def test_ticket_rejects_reason_mapped_only_in_list_schema(self):
        project, corrected = self.ticket_import_fixture()
        invalid = deepcopy(corrected)
        document = invalid["document"]
        detail_schema = deepcopy(document["components"]["schemas"]["Ticket"])
        detail_schema["properties"].pop("resolution")
        response = document["paths"]["/api/tickets/{id}"]["get"]["responses"]["200"]
        response["content"]["application/json"]["schema"] = detail_schema
        contract = self.assert_ticket_mapping_retry(
            project, invalid, corrected, "#/mapping/fields/errorMessage",
        )
        spec = self.select_ticket_split_spec(project, contract["id"])
        self.assertEqual(spec["bindings"]["errorMessage"], "resolution")

    def test_ticket_can_omit_optional_reason_without_fallback_binding(self):
        project, payload = self.ticket_import_fixture()
        payload["mapping"]["fields"].pop("errorMessage")
        properties = payload["document"]["components"]["schemas"]["Ticket"]["properties"]
        properties.pop("resolution")
        self.assertIn("errorMessage", properties)
        status, _, contract = self.json_request("POST", project + "/contracts", payload)
        self.assertEqual(status, 201, contract)
        spec = self.select_ticket_split_spec(project, contract["id"])
        self.assertNotIn("errorMessage", spec["bindings"])
        self.assertNotIn("errorMessage", spec["fieldSources"])
        self.assertEqual(spec["page"]["noReason"], "暂无处理记录")

    def test_ticket_preserves_nested_subject_binding_and_source(self):
        project, payload = self.ticket_import_fixture()
        ticket = payload["document"]["components"]["schemas"]["Ticket"]
        ticket["properties"]["metadata"] = {
            "type": "object", "required": ["subject"], "properties": {"subject": ticket["properties"].pop("subject")},
        }
        ticket["required"][ticket["required"].index("subject")] = "metadata"
        payload["mapping"]["fields"]["name"] = "metadata.subject"
        status, _, contract = self.json_request("POST", project + "/contracts", payload)
        self.assertEqual(status, 201, contract)
        spec = self.select_ticket_split_spec(project, contract["id"])
        self.assertEqual(spec["bindings"]["name"], "metadata.subject")
        self.assertEqual(spec["fieldSources"]["name"], "#/components/schemas/Ticket/properties/metadata/properties/subject")
        subject_filter = next(item for item in spec["filters"] if item["field"] == "name")
        self.assertEqual((subject_filter["parameter"], subject_filter["control"]), ("subject", "text"))

    def test_ticket_rejects_select_without_enum_on_subject(self):
        project, corrected = self.ticket_import_fixture()
        invalid = deepcopy(corrected)
        invalid["mapping"]["filters"][0]["control"] = "select"
        contract = self.assert_ticket_mapping_retry(
            project, invalid, corrected, "#/mapping/filters/0/field",
        )
        spec = self.select_ticket_split_spec(project, contract["id"])
        subject_filter, state_filter = spec["filters"]
        self.assertEqual((subject_filter["parameter"], subject_filter["control"]), ("subject", "text"))
        self.assertNotIn("options", subject_filter)
        self.assertEqual(state_filter["options"], ["OPEN", "CLOSED"])

    def test_ticket_import_accepts_vendor_json_and_preserves_media_source(self):
        project, payload = self.ticket_import_fixture()
        response = payload["document"]["paths"]["/api/tickets"]["get"]["responses"]["200"]
        content = response["content"]
        content["application/vnd.frontcraft.ticket+json"] = content.pop("application/json")
        status, _, imported = self.json_request("POST", project + "/contracts", payload)
        self.assertEqual(status, 201, imported)
        operation = imported["schema"]["operations"]["listTickets"]
        self.assertEqual(operation["response_status"], "200")
        self.assertEqual(operation["response_schema_sources"]["/properties/totalCount"],
                         "#/paths/~1api~1tickets/get/responses/200/content/"
                         "application~1vnd.frontcraft.ticket+json/schema/properties/totalCount")
        spec = self.select_ticket_split_spec(project, imported["id"])
        self.assertEqual(spec["api"]["listPath"], "/api/tickets")
        self.assertEqual(spec["pagination"]["recordsPath"], "data.records")

    def test_ticket_resolves_operation_parameter_ref_and_keeps_usage_pointer(self):
        project, payload = self.ticket_import_fixture()
        document = payload["document"]
        parameters = document["paths"]["/api/tickets"]["get"]["parameters"]
        index = next(i for i, parameter in enumerate(parameters) if parameter["name"] == "pageSize")
        document["components"]["parameters"] = {"PageSize": parameters[index]}
        parameters[index] = {"$ref": "#/components/parameters/PageSize"}
        status, _, contract = self.json_request("POST", project + "/contracts", payload)
        self.assertEqual(status, 201, contract)
        operation = contract["schema"]["operations"]["listTickets"]
        resolved = next(parameter for parameter in operation["parameters"] if parameter["name"] == "pageSize")
        self.assertEqual((resolved["in"], resolved["schema"]["type"]), ("query", "integer"))
        spec = self.select_ticket_split_spec(project, contract["id"])
        self.assertEqual(spec["pagination"]["sizeParameter"], "pageSize")
        self.assertEqual(spec["paginationSources"]["size"], "#/paths/~1api~1tickets/get/parameters/3")

    def test_ticket_falls_back_to_json_success_response_after_non_json_200(self):
        project, payload = self.ticket_import_fixture()
        responses = payload["document"]["paths"]["/api/tickets"]["get"]["responses"]
        responses["202"] = responses["200"]
        responses["200"] = {"description": "Text only", "content": {"text/plain": {"schema": {"type": "string"}}}}
        status, _, imported = self.json_request("POST", project + "/contracts", payload)
        self.assertEqual(status, 201, imported)
        operation = imported["schema"]["operations"]["listTickets"]
        self.assertEqual(operation["response_status"], "202")
        self.assertEqual(operation["response_schema_sources"]["/properties/totalCount"],
                         "#/paths/~1api~1tickets/get/responses/202/content/application~1json/schema/properties/totalCount")
        spec = self.select_ticket_split_spec(project, imported["id"])
        self.assertEqual(spec["pagination"]["totalPath"], "totalCount")

    def test_ticket_reports_unsupported_detail_placeholder_and_accepts_corrected_contract(self):
        project, corrected = self.ticket_import_fixture()
        invalid = deepcopy(corrected)
        paths = invalid["document"]["paths"]
        detail = paths.pop("/api/tickets/{id}")
        detail["get"]["parameters"][0]["name"] = "ticketKey"
        paths["/api/tickets/{ticketKey}"] = detail
        contract = self.assert_ticket_mapping_retry(
            project, invalid, corrected, "#/mapping/detail_operation",
        )
        spec = self.select_ticket_split_spec(project, contract["id"])
        self.assertEqual((spec["api"]["detailPath"], spec["detail"]["param"]), ("/api/tickets/{id}", "id"))
        self.assertEqual(spec["bindings"]["id"], "ticketKey")

    def test_create_run_select_b_and_replay_sse_events(self):
        _, _, run = self.create_run()
        self.assertEqual(run["status"], "waiting_decision")
        status, _, completed = self.json_request(
            "POST", f"/runs/{run['id']}/decisions",
            {"decisionId": "layout-choice", "version": 1, "choice": "B"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(completed["activeRevision"]["layout"], "split")

        status, headers, body = self.request("GET", f"/runs/{run['id']}/events?after=3")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/event-stream"))
        blocks = [block for block in body.decode("utf-8").split("\n\n") if block]
        self.assertEqual([int(block.split("\n", 1)[0].split(": ", 1)[1]) for block in blocks], [4, 5])
        first_event = json.loads(next(line[6:] for line in blocks[0].split("\n") if line.startswith("data: ")))
        second_event = json.loads(next(line[6:] for line in blocks[1].split("\n") if line.startswith("data: ")))
        self.assertEqual(first_event["kind"], "decision.accepted")
        self.assertEqual(second_event["kind"], "run.completed")

    def test_request_key_replay_is_scoped_to_each_project(self):
        project_a, contract_a, run_a = self.create_run()
        project_b, contract_b, run_b = self.create_run()
        self.assertEqual(run_a["requestKey"], run_b["requestKey"])
        self.assertNotEqual(run_a["id"], run_b["id"])
        status, _, completed = self.json_request("POST", f"/runs/{run_a['id']}/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.assertEqual(status, 200)
        self.assertEqual(completed["status"], "succeeded")
        self.assertEqual(run_b["status"], "waiting_decision")
        for project, contract, expected in [(project_a, contract_a, completed), (project_b, contract_b, run_b)]:
            with self.subTest(status=expected["status"]):
                status, _, replayed = self.json_request("POST", f"/projects/{project['id']}/runs", {
                    "contractId": contract["id"], "requirement": expected["requirement"],
                    "requestKey": expected["requestKey"],
                })
                self.assertEqual(status, 201)
                self.assertEqual(replayed, expected)

    def test_stale_pending_decision_does_not_consume_valid_decision(self):
        _, _, run = self.create_run()
        endpoint = f"/runs/{run['id']}"
        pending = run["pendingDecision"]
        valid = {"decisionId": pending["id"], "version": pending["version"], "choice": "B"}
        status, _, rejected = self.json_request("POST", endpoint + "/decisions", {
            **valid, "version": pending["version"] - 1,
        })
        self.assertEqual((status, rejected["error"]["code"]), (409, "conflict"))
        self.assertEqual(self.json_request("GET", endpoint)[2], run)
        status, _, selected = self.json_request("POST", endpoint + "/decisions", valid)
        self.assertEqual(status, 200)
        self.assertEqual(selected["activeRevision"]["layout"], "split")
        self.assertEqual(selected["lastEventSeq"], run["lastEventSeq"] + 2)

    def test_concurrent_same_key_start_returns_one_new_run_and_timeline(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        project, contract, previous = self.create_run()
        endpoint = f"/projects/{project['id']}/runs"
        payload = json.dumps({"contractId": contract["id"], "requirement": "固定 B 分栏",
                              "requestKey": "concurrent-new"}).encode("utf-8")
        ready = Barrier(2, timeout=5)

        def start():
            with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
                ready.wait()
                client.request("POST", endpoint, body=payload, headers={"Content-Type": "application/json"})
                with client.getresponse() as response:
                    return response.status, json.loads(response.read())

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(start)
            second = pool.submit(start)
            responses = [first.result(timeout=12), second.result(timeout=12)]
        self.assertEqual([status for status, _ in responses], [201, 201])
        snapshot = responses[0][1]
        self.assertEqual(snapshot, responses[1][1])
        self.assertNotEqual(snapshot["id"], previous["id"])
        self.assertEqual(snapshot["status"], "waiting_decision")
        status, _, events = self.request("GET", f"/runs/{snapshot['id']}/events")
        self.assertEqual(status, 200)
        self.assertEqual([line for line in events.splitlines() if line.startswith(b"id: ")],
                         [b"id: 1", b"id: 2", b"id: 3"])

    def test_cancelled_run_replays_original_key_but_new_key_can_complete(self):
        project, contract, previous = self.create_run()
        status, _, cancelled = self.json_request("POST", f"/runs/{previous['id']}/cancel", {})
        self.assertEqual(status, 200)
        self.assertEqual(cancelled["status"], "cancelled")
        endpoint = f"/projects/{project['id']}/runs"
        payload = {"contractId": contract["id"], "requirement": previous["requirement"],
                   "requestKey": previous["requestKey"]}
        status, _, replayed = self.json_request("POST", endpoint, payload)
        self.assertEqual(status, 201)
        self.assertEqual(replayed, cancelled)
        status, _, replacement = self.json_request("POST", endpoint, {**payload, "requestKey": "after-cancel"})
        self.assertEqual(status, 201)
        self.assertNotEqual(replacement["id"], previous["id"])
        self.assertEqual(replacement["status"], "waiting_decision")
        status, _, selected = self.json_request("POST", f"/runs/{replacement['id']}/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.assertEqual(status, 200)
        self.assertEqual((selected["status"], selected["activeRevision"]["layout"]), ("succeeded", "split"))
        self.assertEqual(self.json_request("GET", f"/runs/{previous['id']}")[2], cancelled)

    def select_document_split(self, run_path):
        status, _, selected = self.json_request("POST", run_path + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.assertEqual(status, 200, selected)
        self.assertEqual(selected["activeRevision"]["layout"], "split")
        return selected

    def start_second_document_run(self, project, contract):
        status, _, run = self.json_request("POST", f"/projects/{project['id']}/runs", {
            "contractId": contract["id"], "requirement": "优先使用 B 分栏", "requestKey": "second-document-task",
        })
        self.assertEqual(status, 201, run)
        self.assertEqual(run["status"], "waiting_decision")
        return f"/api/runs/{run['id']}"

    def test_concurrent_edits_from_same_base_create_only_one_revision_event(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        _, _, run = self.create_run()
        endpoint = f"/api/runs/{run['id']}"
        selected = self.select_document_split(endpoint)
        base_id = selected["activeRevision"]["id"]
        body = json.dumps({"baseRevisionId": base_id, "instruction": "突出失败原因"}).encode("utf-8")
        ready = Barrier(2, timeout=5)

        def edit():
            with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
                ready.wait()
                client.request("POST", endpoint + "/revisions", body=body, headers={"Content-Type": "application/json"})
                with client.getresponse() as response:
                    return response.status, json.loads(response.read())

        with ThreadPoolExecutor(max_workers=2) as pool:
            edits = [pool.submit(edit) for _ in range(2)]
            responses = sorted((task.result(timeout=12) for task in edits), key=lambda item: item[0])
        self.assertEqual([status for status, _ in responses], [201, 409])
        changed = responses[0][1]
        self.assertEqual(responses[1][1]["error"]["code"], "conflict")
        self.assertEqual(changed["activeRevision"]["parentId"], base_id)
        self.assertEqual(changed["lastEventSeq"], selected["lastEventSeq"] + 1)
        self.assertEqual(self.json_request("GET", endpoint)[2], changed)
        status, _, events = self.request("GET", f"{endpoint}/events?after={selected['lastEventSeq']}")
        self.assertEqual(status, 200)
        self.assertEqual([line for line in events.splitlines() if line.startswith(b"event: ")],
                         [b"event: revision.edited"])

    def test_cancelling_waiting_run_does_not_clear_other_runs_current_revision(self):
        project, contract, original = self.create_run()
        original_path = f"/api/runs/{original['id']}"
        selected = self.select_document_split(original_path)
        waiting_path = self.start_second_document_run(project, contract)
        status, _, cancelled = self.json_request("POST", waiting_path + "/cancel", {})
        self.assertEqual(status, 200)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.json_request("GET", original_path)[2], selected)
        base_id = selected["activeRevision"]["id"]
        status, _, edited = self.json_request("POST", original_path + "/revisions", {
            "baseRevisionId": base_id, "instruction": "突出失败原因",
        })
        self.assertEqual(status, 201, edited)
        self.assertEqual(edited["activeRevision"]["parentId"], base_id)
        self.assertEqual(self.json_request("GET", waiting_path)[2], cancelled)

    def test_superseded_run_cannot_be_edited_even_with_its_latest_base(self):
        project, contract, original = self.create_run()
        original_path = f"/api/runs/{original['id']}"
        previous = self.select_document_split(original_path)
        current_path = self.start_second_document_run(project, contract)
        current = self.select_document_split(current_path)
        previous_id = previous["activeRevision"]["id"]
        current_id = current["activeRevision"]["id"]
        self.assertNotEqual(previous_id, current_id)
        status, _, rejected = self.json_request("POST", original_path + "/revisions", {
            "baseRevisionId": previous_id, "instruction": "突出失败原因",
        })
        self.assertEqual((status, rejected["error"]["code"]), (409, "conflict"))
        self.assertEqual(self.json_request("GET", original_path)[2], previous)
        self.assertEqual(self.json_request("GET", current_path)[2], current)

    def test_sse_replays_edit_and_restore_with_matching_revision_lineage(self):
        _, _, run = self.create_run()
        endpoint = f"/api/runs/{run['id']}"
        selected = self.select_document_split(endpoint)
        first_id = selected["activeRevision"]["id"]
        status, _, edited = self.json_request("POST", endpoint + "/revisions", {
            "baseRevisionId": first_id, "instruction": "突出失败原因",
        })
        self.assertEqual(status, 201, edited)
        second_id = edited["activeRevision"]["id"]
        status, _, restored = self.json_request("POST", endpoint + "/revisions", {
            "baseRevisionId": second_id, "restoreParent": True,
        })
        self.assertEqual(status, 201, restored)
        third_id = restored["activeRevision"]["id"]
        cursor = selected["lastEventSeq"]
        status, headers, raw = self.request("GET", f"{endpoint}/events?after={cursor}")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/event-stream"))
        events = [json.loads(line[6:]) for line in raw.decode("utf-8").splitlines() if line.startswith("data: ")]
        observed = [(event["seq"], event["kind"], event["payload"]["parentId"],
                     event["payload"]["revisionId"], event["payload"]["emphasized"]) for event in events]
        self.assertEqual(observed, [
            (cursor + 1, "revision.edited", first_id, second_id, True),
            (cursor + 2, "revision.restored", second_id, third_id, False),
        ])

    def test_build_api_only_accepts_empty_explicit_request_and_preserves_reports(self):
        _, _, run = self.create_run()
        path = f"/api/runs/{run['id']}"
        revision = f"/api/revisions/{run['candidates'][0]['id']}"
        self.assertEqual(self.json_request('POST', revision + '/build', {})[0], 409)
        _, _, selected = self.json_request('POST', path + '/decisions', {
            'decisionId': 'layout-choice', 'version': 1, 'choice': 'B',
        })
        revision = f"/api/revisions/{selected['activeRevision']['id']}"
        target = revision + '/build'
        for extra in [{'command': 'other'}, {'cache': '.'}, {'image': 'custom'}]:
            self.assertEqual(self.json_request('POST', target, extra)[0], 400)
        self.assertEqual(self.json_request('POST', target + '?path=other', {})[0], 400)
        self.assertEqual(self.request('POST', target, {}, headers={'Origin': 'null'})[0], 403)
        self.assertEqual(self.json_request('GET', revision)[2]['buildChecks'], [])
        status, _, disabled = self.json_request('POST', target, {})
        self.assertEqual(status, 201)
        self.assertEqual(disabled['stage'], 'disabled')
        self.assertEqual(self.json_request('GET', path)[2]['execution']['checks'], {
            'build': 'blocked', 'browser': 'not_run',
        })
        self.close_server()
        self.start_server(build_cache=Path(self.temp_dir.name))
        status, _, missing = self.json_request('POST', target, {})
        self.assertEqual(status, 201)
        self.assertEqual((missing['result'], missing['stage']), ('blocked', 'install'))
        self.assertNotIn(self.temp_dir.name, str(missing))
        self.assertEqual(self.json_request('GET', revision)[2]['buildChecks'], [disabled, missing])
        self.assertEqual(self.json_request('GET', '/api/checks/' + disabled['id'])[2], disabled)
        self.assertEqual(self.json_request('GET', '/api/checks/missing')[0], 404)
        self.assertEqual(self.json_request('POST', '/api/revisions/missing/build', {})[0], 404)
        self.assertEqual(self.json_request('GET', path)[2]['lastEventSeq'], 7)

    def test_ticket_delivery_is_bound_to_current_b_and_latest_matching_offline_build(self):
        import hashlib
        from io import BytesIO
        from zipfile import ZipFile
        from engine.trusted_ticket import ticket_inputs
        from generator.migration_drill import ticket_project_files

        project = self.json_request('POST', '/projects', {'name': '工单'})[2]
        project_url = f"/projects/{project['id']}"
        document, mapping = ticket_inputs()

        def select(document, key, choice='B'):
            contract = self.json_request('POST', project_url + '/contracts', {'document': document, 'mapping': mapping})[2]
            run = self.json_request('POST', project_url + '/runs', {
                'contractId': contract['id'], 'requirement': 'B', 'requestKey': key, 'mode': 'fixed',
            })[2]
            return self.json_request('POST', f"/runs/{run['id']}/decisions", {
                'decisionId': 'layout-choice', 'version': 1, 'choice': choice,
            })[2]

        alternative = select(document, 'alternative', 'A')
        self.assertNotIn('ticketDelivery', alternative)
        self.assertEqual(self.request('POST', f"/revisions/{alternative['activeRevision']['id']}/ticket-build", {})[0], 409)
        selected = select(document, 'ticket')
        revision = selected['activeRevision']
        build_url = f"/api/revisions/{revision['id']}/ticket-build"
        export_url = f"/api/runs/{selected['id']}/ticket-export"
        self.assertEqual(selected['ticketDelivery'], {'buildEnabled': False, 'build': None})
        self.assertEqual(self.json_request('POST', build_url, {})[2]['result'], 'blocked')
        self.assertEqual(self.request('POST', export_url, {})[0], 409)
        self.assertEqual(self.request('POST', build_url, {'path': 'external'})[0], 400)
        self.assertEqual(self.request('POST', export_url + '?path=external', {})[0], 400)
        files = ticket_project_files(revision['spec'])
        project_hash = hashlib.sha256(json.dumps(files, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.close_server()
        with patch('apps.api.server.DockerBuild') as docker:
            ticket = docker.return_value.build_ticket
            ticket.side_effect = [
                {'result': 'passed', 'projectHash': 'wrong', 'summary': '哈希不匹配'},
                {'result': 'passed', 'projectHash': project_hash, 'summary': '通过'},
                {'result': 'failed', 'summary': '该版本最新构建失败'},
                {'result': 'passed', 'projectHash': project_hash, 'summary': '通过'},
            ]
            self.start_server(build_cache=Path(self.temp_dir.name))
            self.assertEqual(self.json_request('POST', build_url, {})[0], 201)
            self.assertEqual(self.request('POST', export_url, {})[0], 409)
            self.assertEqual(self.json_request('POST', build_url, {})[0], 201)
            status, headers, archive = self.request('POST', export_url, {})
            self.assertEqual(status, 200)
            self.assertIn('frontcraft-tickets-b-split.zip', headers['Content-Disposition'])
            with ZipFile(BytesIO(archive)) as bundle:
                self.assertEqual({name: bundle.read(name).decode() for name in bundle.namelist()}, files)
            self.assertEqual(self.request('POST', export_url, {})[2], archive)
            self.assertEqual(self.request('POST', export_url.replace('/ticket-export', '/export'), {})[0], 409)
            self.assertEqual(self.request('POST', build_url.replace('/ticket-build', '/browser'), {})[0], 409)
            self.assertEqual(self.request('POST', build_url, {})[0], 201)
            self.assertEqual(self.request('POST', export_url, {})[0], 409)
            self.assertEqual(self.request('POST', build_url, {})[0], 201)
            changed = deepcopy(document)
            changed['info']['version'] = '2.0.0'
            replacement = select(changed, 'unknown')
            self.assertNotIn('ticketDelivery', replacement)
            self.assertEqual(self.request('POST', f"/revisions/{replacement['activeRevision']['id']}/ticket-build", {})[0], 409)
            self.assertEqual(self.request('POST', export_url, {})[0], 409)
            self.assertEqual(ticket.call_count, 4)
            docker.return_value.assert_not_called()

    def test_current_revision_export_requires_latest_matching_passed_build(self):
        _, _, run = self.create_run()
        export_path = f"/api/runs/{run['id']}/export"
        self.assertEqual(self.json_request("POST", export_path, {})[0], 409)

        selected = self.json_request("POST", f"/api/runs/{run['id']}/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })[2]
        self.assertEqual(self.request("POST", export_path, {})[0], 409)
        revision = selected["activeRevision"]
        from generator import document_files
        import hashlib
        project_hash = hashlib.sha256(json.dumps(
            document_files(revision["spec"]), sort_keys=True, ensure_ascii=False
        ).encode("utf-8")).hexdigest()

        self.close_server()
        with patch("apps.api.server.DockerBuild") as docker:
            docker.return_value.side_effect = [
                {"result": "passed", "projectHash": project_hash, "summary": "构建通过"},
                {"result": "failed", "projectHash": project_hash, "summary": "后续构建失败"},
            ]
            self.start_server(build_cache=Path(self.temp_dir.name))
            self.assertEqual(self.json_request("GET", f"/api/runs/{run['id']}")[0], 200)
            self.assertEqual(self.json_request("GET", f"/api/revisions/{revision['id']}")[0], 200)
            build_status, _, passed = self.json_request("POST", f"/api/revisions/{revision['id']}/build", {})
            self.assertEqual(build_status, 201, passed)
            self.assertEqual(passed["result"], "passed")
            status, headers, archive = self.request("POST", export_path, {})
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], "application/zip")
            self.assertIn("frontcraft-documents-b-split.zip", headers["Content-Disposition"])
            from zipfile import ZipFile
            from io import BytesIO
            with ZipFile(BytesIO(archive)) as bundle:
                self.assertCountEqual(bundle.namelist(), [
                    "README.md", "documents.json", "index.html", "package-lock.json",
                    "package.json", "src/App.vue", "src/env.d.ts", "src/main.ts", "tsconfig.json", "vite.config.ts",
                ])
                instructions = bundle.read("README.md").decode("utf-8")
                for command in ("npm ci", "npm run typecheck", "npm run build", "npm run dev"):
                    self.assertIn(command, instructions)
                lock = Path(__file__).resolve().parents[1] / "artifacts/documents-b-split/package-lock.json"
                self.assertEqual(bundle.read("package-lock.json"), lock.read_bytes().replace(b"\r\n", b"\n"))
                self.assertNotIn("node_modules", bundle.namelist())
                self.assertNotIn(".env", bundle.namelist())

            _, _, failed = self.json_request("POST", f"/api/revisions/{revision['id']}/build", {})
            self.assertEqual(failed["result"], "failed")
            self.assertEqual(self.json_request("POST", export_path, {})[0], 409)
            self.assertEqual(self.json_request("POST", export_path, {"path": "."})[0], 400)

    def test_restored_revision_cannot_reuse_original_build_even_with_same_source(self):
        import hashlib
        from generator import document_files

        _, _, run = self.create_run()
        endpoint = f"/api/runs/{run['id']}"
        status, _, selected = self.json_request("POST", endpoint + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.assertEqual(status, 200)
        original = selected["activeRevision"]
        project_hash = hashlib.sha256(json.dumps(
            document_files(original["spec"]), sort_keys=True, ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        self.close_server()
        with patch("apps.api.server.DockerBuild") as docker:
            fake_build = docker.return_value
            fake_build.return_value = {"result": "passed", "projectHash": project_hash, "summary": "固定通过报告"}
            self.start_server(build_cache=Path(self.temp_dir.name))

            def record_build(revision_id):
                status, _, report = self.json_request("POST", f"/api/revisions/{revision_id}/build", {})
                self.assertEqual(status, 201)
                self.assertEqual((report["result"], report["revisionId"]), ("passed", revision_id))

            export = endpoint + "/export"
            record_build(original["id"])
            self.assertEqual(self.request("POST", export, {})[0], 200)
            status, _, edited = self.json_request("POST", endpoint + "/revisions", {
                "baseRevisionId": original["id"], "instruction": "突出失败原因",
            })
            self.assertEqual(status, 201)
            self.assertNotEqual(edited["activeRevision"]["sourceHash"], original["sourceHash"])
            status, _, rolled_back = self.json_request("POST", endpoint + "/revisions", {
                "baseRevisionId": edited["activeRevision"]["id"], "restoreParent": True,
            })
            self.assertEqual(status, 201)
            restored = rolled_back["activeRevision"]
            self.assertNotEqual(restored["id"], original["id"])
            self.assertEqual(restored["sourceHash"], original["sourceHash"])
            status, _, conflict = self.json_request("POST", export, {})
            self.assertEqual((status, conflict["error"]["code"]), (409, "conflict"))
            self.assertEqual(fake_build.call_count, 1)
            record_build(restored["id"])
            self.assertEqual(self.request("POST", export, {})[0], 200)
            self.assertEqual(fake_build.call_count, 2)

    def start_with_passed_export_fixture(self, revision):
        import hashlib
        from generator import document_files

        files = document_files(revision["spec"])
        project_hash = hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        self.close_server()
        with patch("apps.api.server.DockerBuild") as docker:
            docker.return_value.return_value = {
                "result": "passed", "projectHash": project_hash, "summary": "固定通过报告",
            }
            self.start_server(build_cache=Path(self.temp_dir.name))
            status, _, report = self.json_request("POST", f"/api/revisions/{revision['id']}/build", {})
            self.assertEqual(status, 201, report)
            self.assertEqual((report["revisionId"], report["result"]), (revision["id"], "passed"))
        return report

    def test_export_of_passed_run_stops_when_another_run_becomes_active(self):
        project, contract, original = self.create_run()
        decision = {"decisionId": "layout-choice", "version": 1, "choice": "B"}
        endpoint = f"/api/runs/{original['id']}"
        status, _, selected = self.json_request("POST", endpoint + "/decisions", decision)
        self.assertEqual(status, 200)
        previous_revision = selected["activeRevision"]
        passed = self.start_with_passed_export_fixture(previous_revision)
        self.assertEqual(self.request("POST", endpoint + "/export", {})[0], 200)
        status, _, replacement = self.json_request("POST", f"/projects/{project['id']}/runs", {
            "contractId": contract["id"], "requirement": original["requirement"], "requestKey": "next-export-task",
        })
        self.assertEqual(status, 201)
        self.assertEqual(self.request("POST", endpoint + "/export", {})[0], 200)
        status, _, current = self.json_request("POST", f"/api/runs/{replacement['id']}/decisions", decision)
        self.assertEqual(status, 200)
        self.assertNotEqual(current["activeRevision"]["id"], previous_revision["id"])
        status, _, rejected = self.json_request("POST", endpoint + "/export", {})
        self.assertEqual((status, rejected["error"]["code"]), (409, "conflict"))
        self.assertEqual(self.json_request("GET", f"/api/checks/{passed['id']}")[2], passed)

    def test_same_revision_zip_bytes_survive_api_restart_without_rebuild(self):
        _, _, run = self.create_run()
        endpoint = f"/api/runs/{run['id']}"
        status, _, selected = self.json_request("POST", endpoint + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.assertEqual(status, 200)
        revision = selected["activeRevision"]
        passed = self.start_with_passed_export_fixture(revision)
        status, headers, first = self.request("POST", endpoint + "/export", {})
        self.assertEqual((status, headers["Content-Type"]), (200, "application/zip"))
        self.assertTrue(first.startswith(b"PK\x03\x04"))
        self.close_server()
        self.start_server()
        status, headers, restarted = self.request("POST", endpoint + "/export", {})
        self.assertEqual((status, headers["Content-Type"]), (200, "application/zip"))
        self.assertEqual(restarted, first)
        saved = self.json_request("GET", f"/api/revisions/{revision['id']}")[2]
        self.assertEqual(saved["buildChecks"], [passed])

    def test_edited_revision_zip_contains_current_style_and_unchanged_lockfile(self):
        from io import BytesIO
        from zipfile import ZipFile

        _, _, run = self.create_run()
        endpoint = f"/api/runs/{run['id']}"
        selected = self.select_document_split(endpoint)
        original = selected["activeRevision"]
        self.start_with_passed_export_fixture(original)
        status, _, before = self.request("POST", endpoint + "/export", {})
        self.assertEqual(status, 200)
        status, _, updated = self.json_request("POST", endpoint + "/revisions", {
            "baseRevisionId": original["id"], "instruction": "突出失败原因",
        })
        self.assertEqual(status, 201, updated)
        self.start_with_passed_export_fixture(updated["activeRevision"])
        status, _, after = self.request("POST", endpoint + "/export", {})
        self.assertEqual(status, 200)
        with ZipFile(BytesIO(before)) as original_zip, ZipFile(BytesIO(after)) as edited_zip:
            self.assertNotIn(b".failure-reason.emphasized", original_zip.read("src/App.vue"))
            self.assertIn(b".failure-reason.emphasized", edited_zip.read("src/App.vue"))
            for name in ("package-lock.json", "documents.json"):
                self.assertEqual(edited_zip.read(name), original_zip.read(name))

    def test_current_revision_export_rejects_non_fixed_run_after_passed_build(self):
        _, _, run = self.create_run()
        selected = self.json_request("POST", f"/api/runs/{run['id']}/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })[2]
        revision = selected["activeRevision"]
        from generator import document_files
        import hashlib
        project_hash = hashlib.sha256(json.dumps(
            document_files(revision["spec"]), sort_keys=True, ensure_ascii=False
        ).encode("utf-8")).hexdigest()
        self.close_server()
        with patch("apps.api.server.DockerBuild") as docker:
            docker.return_value.return_value = {"result": "passed", "projectHash": project_hash,
                                                "summary": "构建通过"}
            self.start_server(build_cache=Path(self.temp_dir.name))
            self.assertEqual(self.json_request("POST", f"/api/revisions/{revision['id']}/build", {})[0], 201)
            with self.server.runtime.connection:
                self.server.runtime.connection.execute("UPDATE runs SET mode = 'live' WHERE id = ?", (run["id"],))
            self.assertEqual(self.json_request("POST", f"/api/runs/{run['id']}/export", {})[0], 409)

    def test_current_revision_export_rejects_build_hash_mismatch(self):
        _, _, run = self.create_run()
        selected = self.json_request("POST", f"/api/runs/{run['id']}/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })[2]
        revision = selected["activeRevision"]
        self.close_server()
        with patch("apps.api.server.DockerBuild") as docker:
            docker.return_value.return_value = {"result": "passed", "projectHash": "0" * 64,
                                                "summary": "伪造的通过报告"}
            self.start_server(build_cache=Path(self.temp_dir.name))
            self.json_request("POST", f"/api/revisions/{revision['id']}/build", {})
            self.assertEqual(self.json_request("POST", f"/api/runs/{run['id']}/export", {})[0], 409)

    def test_browser_http_gates_and_persists_reports(self):
        _, _, run = self.create_run()
        selected = self.json_request("POST", f"/api/runs/{run['id']}/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })[2]
        revision = f"/api/revisions/{selected['activeRevision']['id']}"
        target = revision + "/browser"
        self.assertEqual(self.json_request("POST", target, {})[0], 409)
        self.assertEqual(self.json_request("GET", revision)[2]["browserChecks"], [])
        for body in [[], {"url": "https://example.invalid"}, {"path": "."}, {"command": "chrome"}]:
            self.assertEqual(self.json_request("POST", target, body)[0], 400)
        self.assertEqual(self.json_request("POST", target + "?url=", {})[0], 400)
        self.assertEqual(self.request("POST", target, {}, headers={"Origin": "null"})[0], 403)
        self.assertEqual(self.json_request("POST", "/api/revisions/missing/browser", {})[0], 404)
        self.assertEqual(self.json_request("GET", "/api/browser-checks/missing")[0], 404)
        self.close_server()
        root = Path(self.temp_dir.name)
        with patch("apps.api.server.DockerBuild") as docker, patch("apps.api.server.BrowserCheck") as browser:
            docker.return_value.return_value = {"result": "passed", "summary": "构建通过"}
            browser.return_value.return_value = {"result": "passed", "summary": "浏览器检查通过", "viewports": []}
            self.start_server(build_cache=root, browser_cache=root, browser_evidence=root, playwright_path=root)
            build = self.json_request("POST", revision + "/build", {})[2]
            status, _, browser_report = self.json_request("POST", target, {})
        self.assertEqual(status, 201)
        self.assertEqual(browser_report["buildCheckId"], build["id"])
        report_path = "/api/browser-checks/" + browser_report["id"]
        self.close_server()
        self.start_server()
        self.assertEqual(self.json_request("GET", report_path)[2], browser_report)
        self.assertEqual(self.json_request("GET", revision)[2]["browserChecks"], [browser_report])
        self.assertEqual(self.json_request("GET", f"/api/runs/{run['id']}")[2]["execution"]["checks"]["browser"], "passed")
        status, _, disabled = self.json_request("POST", target, {})
        self.assertEqual((status, disabled["result"], disabled["stage"]), (201, "blocked", "disabled"))

    def test_browser_runner_rejects_partial_config_non_loopback_and_live(self):
        root = Path(self.temp_dir.name)
        db = root / "unsafe-browser.sqlite3"
        complete = {"browser_cache": root, "browser_evidence": root, "playwright_path": root}
        for options in [{"browser_cache": root}, {**complete, "host": "0.0.0.0"}, {
            **complete, "live_send": lambda _: None, "terminal_confirm": lambda *_: False,
        }]:
            with self.assertRaises(ValueError):
                create_server(db, **options)
        self.assertFalse(db.exists())

    def test_build_runner_requires_loopback_and_separate_live_service(self):
        root = Path(self.temp_dir.name)
        for options in [{'host': '0.0.0.0'}, {'live_send': lambda _: None, 'terminal_confirm': lambda *_: False}]:
            with self.assertRaises(ValueError):
                create_server(root / 'unsafe.sqlite3', build_cache=root, **options)
        self.assertFalse((root / 'unsafe.sqlite3').exists())

    def test_follow_waits_for_decision_and_resumes_after_restart(self):
        _, _, run = self.create_run()
        path = f"/runs/{run['id']}"
        self.close_server()
        self.start_server()
        self.assertEqual(self.json_request("GET", path)[2], run)
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)) as subscriber:
            subscriber.request("GET", path + "/events?after=1&follow=1", headers={"Last-Event-ID": "2"})
            with subscriber.getresponse() as stream:
                self.assertEqual(stream.status, 200)
                self.assertEqual(stream.readline(), b"id: 3\n")
                decision = {"decisionId": "layout-choice", "version": 1, "choice": "B"}
                status, _, completed = self.json_request("POST", path + "/decisions", decision)
                self.assertEqual(status, 200)
                remaining = stream.read().decode().splitlines()
                self.assertEqual([line for line in remaining if line.startswith("id:")], ["id: 4", "id: 5"])
        self.assertEqual(self.json_request("POST", path + "/decisions", decision)[0], 409)
        self.assertEqual(self.json_request("GET", path)[2], completed)
        self.assertEqual(completed["candidates"], run["candidates"])
        self.assertEqual(completed["lastEventSeq"], 5)
        self.assertEqual(self.request("GET", path + "/events?after=5&follow=1")[2], b"")

    def test_follow_uses_newer_query_cursor_instead_of_stale_header(self):
        _, _, run = self.create_run()
        path = f"/runs/{run['id']}"
        status, _, completed = self.json_request("POST", path + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.assertEqual(status, 200)
        self.assertEqual(completed["status"], "succeeded")
        last = completed["lastEventSeq"]
        status, headers, body = self.request("GET", f"{path}/events?after={last - 1}&follow=1",
                                            headers={"Last-Event-ID": str(last - 2)})
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/event-stream"))
        lines = body.decode("utf-8").splitlines()
        self.assertEqual([line for line in lines if line.startswith("id: ")], [f"id: {last}"])
        event, = [json.loads(line[6:]) for line in lines if line.startswith("data: ")]
        self.assertEqual(event["kind"], "run.completed")

    def test_follow_rejects_invalid_cursor_before_streaming(self):
        _, _, run = self.create_run()
        path = f"/runs/{run['id']}/events?follow=1"
        self.connection.request("GET", path, headers={"Last-Event-ID": "bad"})
        with self.connection.getresponse() as response:
            self.assertEqual(response.status, 400)
        self.assertEqual(self.request("GET", path + "&after=-1")[0], 400)
        self.assertEqual(self.request("GET", "/runs/missing/events?follow=1")[0], 404)

    def test_edit_and_restore_keep_immutable_revisions_and_show_source_diff(self):
        _, _, run = self.create_run()
        path = f"/runs/{run['id']}"
        _, _, selected = self.json_request("POST", path + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        base = selected["activeRevision"]
        edit = {"baseRevisionId": base["id"], "instruction": "让失败原因更醒目，窄屏换成抽屉，保留现在的筛选"}
        status, _, changed = self.json_request("POST", path + "/revisions", edit)
        self.assertEqual(status, 201)
        child = changed["activeRevision"]
        self.assertEqual(child["parentId"], base["id"])
        expected = json.loads(json.dumps(base["spec"]))
        expected["detail"]["emphasizeFailure"] = True
        self.assertEqual(child["spec"], expected)
        self.assertNotEqual(child["sourceHash"], base["sourceHash"])
        self.assertEqual(changed["candidates"], selected["candidates"])
        self.assertEqual(self.json_request("POST", path + "/revisions", edit)[0], 409)
        self.close_server()
        self.start_server()
        self.assertEqual(self.json_request("GET", path)[2], changed)
        status, _, restored = self.json_request("POST", path + "/revisions", {
            "baseRevisionId": child["id"], "restoreParent": True,
        })
        self.assertEqual(status, 201)
        current = restored["activeRevision"]
        self.assertEqual(current["parentId"], child["id"])
        self.assertEqual(current["spec"], base["spec"])
        self.assertEqual(current["sourceHash"], base["sourceHash"])
        self.assertNotEqual(current["id"], base["id"])
        self.assertEqual(restored["lastEventSeq"], 7)
        status, _, revision = self.json_request("GET", f"/revisions/{child['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(revision["spec"], child["spec"])
        self.assertIn("+.failure-reason.emphasized", revision["sourceDiff"])
        self.assertEqual(len(revision["documents"]), 23)
        self.assertEqual(self.json_request("GET", "/revisions/missing")[0], 404)

    def test_invalid_edits_leave_candidates_and_timeline_unchanged(self):
        _, _, run = self.create_run()
        path = f"/runs/{run['id']}"
        def edit(base, **fields):
            return self.json_request("POST", path + "/revisions", {"baseRevisionId": base, **fields})[0]
        self.assertEqual(edit(run["candidates"][0]["id"], instruction="突出失败原因"), 409)
        _, _, selected = self.json_request("POST", path + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        base = selected["activeRevision"]["id"]
        self.assertEqual(edit(base, restoreParent=True), 409)
        self.assertEqual(edit(base, instruction="不要突出失败原因"), 400)
        self.assertEqual(edit(base, instruction="突出失败原因", restoreParent=True), 400)
        self.assertEqual(self.json_request("GET", path)[2], selected)
        self.assertEqual(edit(base, instruction="突出失败原因"), 201)
        changed = self.json_request("GET", path)[2]
        self.assertEqual(edit(changed["activeRevision"]["id"], instruction="突出失败原因"), 409)
        self.assertEqual(self.json_request("GET", path)[2], changed)

    def test_cancel_ends_subscription_once_and_keeps_candidates_on_restart(self):
        _, _, run = self.create_run()
        path = f"/runs/{run['id']}"
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)) as subscriber:
            subscriber.request("GET", path + "/events?after=3&follow=1")
            with subscriber.getresponse() as stream:
                self.assertEqual(stream.readline(), b": connected\n")
                self.assertEqual(stream.readline(), b"\n")
                status, _, cancelled = self.json_request("POST", path + "/cancel", {})
                self.assertEqual(status, 200)
                self.assertEqual(cancelled["status"], "cancelled")
                self.assertIsNone(cancelled["pendingDecision"])
                self.assertIsNone(cancelled["activeRevision"])
                self.assertEqual(cancelled["candidates"], run["candidates"])
                self.assertEqual(cancelled["lastEventSeq"], 4)
                self.assertIn(b"id: 4\nevent: run.cancelled\n", stream.read())
        self.close_server()
        self.start_server()
        self.assertEqual(self.json_request("GET", path)[2], cancelled)
        self.assertEqual(self.json_request("POST", path + "/cancel", {})[2], cancelled)
        self.assertEqual(self.json_request("POST", path + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })[0], 409)
        self.assertEqual(self.json_request("GET", path)[2], cancelled)

    def test_completed_run_cannot_be_cancelled(self):
        _, _, run = self.create_run()
        path = f"/runs/{run['id']}"
        _, _, selected = self.json_request("POST", path + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.assertEqual(self.json_request("POST", path + "/cancel", {})[0], 409)
        self.assertEqual(self.json_request("GET", path)[2], selected)

    def test_budget_error_is_distinct_and_last_good_revision_is_preserved(self):
        _, _, run = self.create_run()
        path = f"/runs/{run['id']}"
        _, _, selected = self.json_request("POST", path + "/decisions", {
            "decisionId": "layout-choice", "version": 1, "choice": "B",
        })
        self.server.runtime.agent.max_calls = 0
        status, _, error = self.json_request("POST", path + "/revisions", {
            "baseRevisionId": selected["activeRevision"]["id"], "instruction": "突出失败原因",
        })
        self.assertEqual(status, 422)
        self.assertEqual(error["error"]["code"], "budget_exhausted")
        self.assertEqual(self.json_request("GET", path)[2], selected)

    def test_api_prefix_supports_writes_snapshots_and_events_without_cors(self):
        origin = {"Origin": f"http://127.0.0.1:{self.server.server_port}"}
        status, headers, _ = self.request("POST", "/api/projects", {"name": "工作台"}, headers=origin)
        self.assertEqual(status, 201)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        _, _, run = self.create_run()
        for prefix in ("", "/api"):
            base = f"{prefix}/runs/{run['id']}"
            status, headers, body = self.request("GET", base, headers=origin)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), run)
            self.assertNotIn("Access-Control-Allow-Origin", headers)
            status, headers, body = self.request("GET", base + "/events?after=2", headers=origin)
            self.assertEqual(status, 200)
            self.assertTrue(body.startswith(b"id: 3\n"))
            self.assertNotIn("Access-Control-Allow-Origin", headers)
        status, headers, _ = self.request("GET", "/api/runs/run-missing")
        self.assertEqual(status, 404)
        self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_cross_origin_browser_requests_are_rejected_before_mutation(self):
        _, _, run = self.create_run()
        for prefix in ("", "/api"):
            base = f"{prefix}/runs/{run['id']}"
            for headers in ({"Origin": "http://127.0.0.1:1"}, {"Origin": "null"},
                            {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
                            {"Host": "untrusted.test", "Origin": "http://untrusted.test"}):
                status, response_headers, _ = self.request("POST", base + "/cancel", {}, headers=headers)
                self.assertEqual(status, 403)
                self.assertNotIn("Access-Control-Allow-Origin", response_headers)
                self.assertEqual(self.request("GET", base + "/events", headers=headers)[0], 403)
        self.assertEqual(self.json_request("GET", f"/runs/{run['id']}")[2], run)

    def test_cross_origin_post_with_delayed_body_returns_forbidden(self):
        self.connection.putrequest("POST", "/api/projects")
        self.connection.putheader("Origin", "http://127.0.0.1:1")
        self.connection.putheader("Content-Length", "2")
        self.connection.endheaders()
        sleep(0.02)  # Allow the server to process headers before the body arrives.
        self.connection.send(b"{}")
        with self.connection.getresponse() as response:
            self.assertEqual(response.status, 403)
            self.assertEqual(json.loads(response.read())["error"]["code"], "forbidden")

    def test_static_workbench_is_opt_in_and_only_serves_built_files(self):
        self.assertEqual(self.request("GET", "/")[0], 404)
        web_root = Path(self.temp_dir.name) / "web"
        (web_root / "assets").mkdir(parents=True)
        (web_root / "index.html").write_text("<main>FrontCraft</main>", encoding="utf-8")
        (web_root / "assets/main-a.js").write_text("export {}", encoding="utf-8")
        (web_root / "assets/main_b.css").write_text("body {}", encoding="utf-8")
        (web_root / "assets/private.json").write_text("{}", encoding="utf-8")
        self.close_server()
        self.start_server(web_root=web_root)
        for url, mime, body in (("/", "text/html", b"<main>FrontCraft</main>"),
                                ("/assets/main-a.js?v=1", "text/javascript", b"export {}"),
                                ("/assets/main_b.css", "text/css", b"body {}")):
            status, headers, content = self.request("GET", url)
            self.assertEqual(status, 200)
            self.assertEqual(content, body)
            self.assertTrue(headers["Content-Type"].startswith(mime))
            self.assertNotIn("Access-Control-Allow-Origin", headers)
        for url in ("/assets/", "/assets/private.json", "/assets/missing.js", "/api/", "/api/index.html",
                    "/api/assets/main-a.js", "/runtime.sqlite3", "/assets/../index.html"):
            self.assertEqual(self.request("GET", url)[0], 404, url)

    def test_options_does_not_advertise_cross_origin_access(self):
        status, headers, _ = self.request("OPTIONS", "/projects")
        self.assertEqual(status, 204)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertNotIn("Access-Control-Allow-Methods", headers)
        self.assertNotIn("Access-Control-Allow-Headers", headers)

    def test_live_approval_endpoint_is_local_and_does_not_send_requests(self):
        status, _, project = self.json_request("POST", "/projects", {"name": "文档管理"})
        self.assertEqual(status, 201)
        status, headers, approval = self.json_request("POST", "/api/model/approvals", {
            "projectId": project["id"], "model": "deepseek-flash", "maxCalls": 2,
            "budgetMicroCny": 50000,
            "scope": ["requirement", "operation_names", "tool_definitions"],
        })
        self.assertEqual(status, 201)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(approval["status"], "ready")
        status, _, status_payload = self.json_request("GET", "/api/model/status")
        self.assertEqual(status, 200)
        self.assertEqual(status_payload["live"]["available"], False)
        self.assertEqual(status_payload["live"]["requiresApproval"], True)
        self.assertEqual(status_payload["live"]["model"], "deepseek-flash")
        self.assertEqual(status_payload["provider"]["provider"], "deepseek")
        self.assertEqual(status_payload["provider"]["protocol"], "responses")
        self.assertFalse(status_payload["ticketLive"]["available"])
        self.assertTrue(status_payload["ticketLive"]["requiresApproval"])
        self.assertFalse(status_payload["ticketLive"]["hasUnsettledRequest"])
        self.assertNotIn("apiKey", json.dumps(status_payload))

    def test_ticket_live_result_is_recoverable_only_for_same_request_and_run(self):
        self.close_server()
        self.start_server(ticket_live_send=ticket_model_response)
        _, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model/live"
        approval = self.json_request("POST", endpoint + "/approvals", {
            "provider": "deepseek", "model": "deepseek-flash", "maxCalls": 1,
            "budgetMicroCny": 50_000, "scope": ["requirement", "current_copy", "current_display", "tool_definitions"],
        })[2]
        preview = self.json_request("POST", endpoint + "/preview", {
            "approvalId": approval["id"], "requirement": "把标题改为「值班工单」",
        })[2]
        ids = {"approvalId": approval["id"], "requestId": preview["id"]}
        path = f"{endpoint}/approvals/{approval['id']}/results/{preview['id']}"
        self.assertEqual(self.json_request("GET", path)[0], 404)
        latest = endpoint + "/latest"
        self.assertEqual(self.json_request("GET", latest)[2]["request"]["status"], "preview")
        submitted = self.json_request("POST", endpoint + "/submit", ids)[2]
        snapshot = self.json_request("GET", latest)[2]
        self.assertEqual(snapshot["request"]["id"], preview["id"])
        self.assertEqual(snapshot["request"]["status"], "consumed")
        self.assertNotIn("payload", snapshot["request"])
        self.assertEqual(snapshot["approval"], self.json_request("GET", endpoint + "/approvals/" + approval["id"])[2])
        status, _, result = self.json_request("GET", path)
        self.assertEqual(status, 200)
        self.assertEqual(result, submitted)
        self.assertEqual(result["runId"], run["id"])
        self.assertNotIn("payload", result)
        self.assertEqual(self.json_request("GET", path.replace(run["id"], "other"))[0], 409)
        self.assertEqual(self.json_request("GET", path.replace(approval["id"], "other"))[0], 404)
        confirm = {**ids, "review": result["review"]}
        self.assertEqual(self.json_request("POST", endpoint + "/confirm", ids)[0], 400)
        self.assertEqual(self.json_request("POST", endpoint + "/confirm", {**ids, "review": {}})[0], 409)
        status, _, saved = self.json_request("POST", endpoint + "/confirm", confirm)
        self.assertEqual(status, 200)
        self.assertEqual(saved["spec"], result["spec"])
        self.assertEqual(self.json_request("POST", endpoint + "/confirm", confirm)[2], saved)
        self.assertEqual(self.json_request("GET", path)[2]["versionId"], saved["id"])
        self.assertTrue(saved["fromLiveProposal"])
        self.assertEqual(self.server.runtime.page_spec_versions(saved["projectId"])[0], saved)
        self.assertEqual(len(self.server.runtime.page_spec_versions(saved["projectId"])), 1)

    def test_ticket_live_status_and_approval_routes_are_bound_to_the_run(self):
        self.close_server()
        self.start_server(ticket_live_send=ticket_model_response)
        project, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model/live"
        approval = self.json_request("POST", endpoint + "/approvals", {
            "provider": "deepseek", "model": "deepseek-flash", "maxCalls": 1,
            "budgetMicroCny": 50_000,
            "scope": ["requirement", "current_copy", "current_display", "tool_definitions"],
        })[2]
        status, _, record = self.json_request(
            "GET", endpoint + "/approvals/" + approval["id"]
        )
        self.assertEqual(status, 200)
        self.assertEqual(record["id"], approval["id"])
        preview = self.json_request("POST", endpoint + "/preview", {
            "approvalId": approval["id"], "requirement": "把标题改为「值班工单」",
        })[2]
        status, _, preview_record = self.json_request(
            "GET", endpoint + "/approvals/" + approval["id"] + "/previews/" + preview["id"]
        )
        self.assertEqual(status, 200)
        self.assertEqual((preview_record["id"], preview_record["status"]), (preview["id"], "preview"))
        self.assertEqual(self.json_request("POST", endpoint + "/dismiss", {
            "approvalId": approval["id"], "requestId": preview["id"],
        })[0], 200)
        status, _, dismissed = self.json_request(
            "GET", endpoint + "/approvals/" + approval["id"] + "/previews/" + preview["id"]
        )
        self.assertEqual(status, 200)
        self.assertEqual(dismissed["status"], "dismissed")
        expired_preview = self.json_request("POST", endpoint + "/preview", {
            "approvalId": approval["id"], "requirement": "把标题改为「过期状态」",
        })[2]
        with patch("engine.ticket_live_policy.time.time", return_value=expired_preview["expiresAt"]):
            status, _, expired = self.json_request(
                "GET", endpoint + "/approvals/" + approval["id"] + "/previews/" + expired_preview["id"]
            )
        self.assertEqual(status, 200)
        self.assertEqual(expired["status"], "expired")
        self.assertEqual(self.json_request("POST", endpoint + "/submit", {
            "approvalId": approval["id"], "requestId": preview["id"],
        })[0], 404)
        status, _, model_status = self.json_request("GET", "/model/status")
        self.assertEqual(status, 200)
        self.assertTrue(model_status["ticketLive"]["available"])
        self.assertEqual(model_status["ticketLive"]["provider"], None)
        self.assertNotIn("fixture", json.dumps(model_status))

    def test_ticket_approval_terms_match_reservation_without_prompt_or_dispatch(self):
        defaults = self.json_request("GET", "/model/status")[2]["ticketLive"]
        self.assertIs(defaults["terminalConfirmationConfigured"], False)
        self.close_server()
        sender, confirm = Mock(), Mock()
        self.start_server(ticket_live_send=sender, ticket_live_confirm=confirm,
                          ticket_live_provider="bailian", ticket_live_model="qwen-plus")
        _, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model/live"
        terms = self.json_request("GET", "/api/model/status")[2]["ticketLive"]
        self.assertIs(terms.get("terminalConfirmationConfigured"), True)
        self.assertEqual(terms["reservedMicroCny"], 18_432)
        self.assertEqual(terms["scope"], ["requirement", "current_copy", "current_display", "tool_definitions"])
        request = {"provider": terms["provider"], "model": terms["model"], "scope": terms["scope"],
                   "maxCalls": 1, "budgetMicroCny": terms["reservedMicroCny"]}
        for invalid, expected in (({"model": "other"}, 409), ({"provider": "deepseek"}, 409),
                                  ({"scope": ["raw_contract"]}, 400), ({"maxCalls": 3}, 400),
                                  ({"budgetMicroCny": 50_001}, 400), ({"requirement": "不应包含需求"}, 400)):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.json_request("POST", endpoint + "/approvals", {**request, **invalid})[0], expected)
        status, _, receipt = self.json_request("POST", endpoint + "/approvals", request)
        self.assertEqual(status, 201)
        self.assertEqual((receipt["runId"], receipt["calls"], receipt["spentMicroCny"]), (run["id"], 0, 0))
        self.assertTrue(receipt["requiresTerminalConfirmation"])
        self.assertEqual(self.server.runtime.connection.execute("SELECT COUNT(*) FROM ticket_live_requests").fetchone()[0], 0)
        preview = self.json_request("POST", endpoint + "/preview", {
            "approvalId": receipt["id"], "requirement": "把标题改为「晚班」",
        })[2]
        self.assertEqual(preview["reservedMicroCny"], receipt["budgetMicroCny"])
        confirm.assert_not_called()
        sender.assert_not_called()

    def test_ticket_live_settled_failure_and_later_budget_block_are_distinct(self):
        from engine.ticket_live_policy import TicketBudget, TICKET_LIVE_SCOPE

        def contradictory_reply(payload):
            reply = ticket_model_response(payload)
            reply["output"] = [{"type": "function_call", "name": "decide_ticket_page_spec",
                                "arguments": json.dumps({"decision": "reject", "question": "private-reason",
                                                         "page": dict(title=None, description=None, reasonLabel=None)})}]
            return reply

        self.close_server()
        sender, confirm = Mock(side_effect=contradictory_reply), Mock(return_value=True)
        self.start_server(ticket_live_send=sender, ticket_live_confirm=confirm,
                          ticket_budget=TicketBudget("round", 1, 18_432))
        for status, code, reason in ((400, "invalid_request", "settled_decision_conflict"),
                                     (422, "budget_exhausted", "ordinal_mismatch")):
            _, run = self.create_ticket_run()
            endpoint = f"/runs/{run['id']}/ticket-model/live"
            approval = self.json_request("POST", endpoint + "/approvals", {
                "provider": "deepseek", "model": "deepseek-flash", "maxCalls": 1,
                "budgetMicroCny": 18_432, "scope": list(TICKET_LIVE_SCOPE),
            })[2]
            preview = self.json_request("POST", endpoint + "/preview", {
                "approvalId": approval["id"], "requirement": "把标题改为「晨班工单」",
            })[2]
            actual, _, result = self.json_request("POST", endpoint + "/submit", {
                "approvalId": approval["id"], "requestId": preview["id"],
            })
            self.assertEqual((actual, result["error"]["code"]), (status, code))
            self.assertEqual(result["error"]["reason"], reason)
            for private in ("private-reason", "晨班工单", approval["id"], preview["id"]):
                self.assertNotIn(private, str(result))
            self.assertEqual(self.json_request("GET", f"/projects/{run['projectId']}/page-specs")[2], [])
        sender.assert_called_once()
        confirm.assert_called_once()
        row = self.server.runtime.connection.execute(
            "SELECT COUNT(*), COUNT(usage_json), COUNT(proposal_json) FROM ticket_live_attempts"
        ).fetchone()
        self.assertEqual(tuple(row), (1, 1, 0))

    def test_ticket_live_api_blocks_follow_up_after_unknown_usage(self):
        self.close_server()
        self.start_server(ticket_live_send=lambda payload: {"status": "completed"})
        _, run = self.create_ticket_run()
        endpoint = f"/runs/{run['id']}/ticket-model/live"
        approval = self.json_request("POST", endpoint + "/approvals", {
            "provider": "deepseek", "model": "deepseek-flash", "maxCalls": 2,
            "budgetMicroCny": 50_000,
            "scope": ["requirement", "current_copy", "current_display", "tool_definitions"],
        })[2]
        first = self.json_request("POST", endpoint + "/preview", {
            "approvalId": approval["id"], "requirement": "把标题改为「未知用量」",
        })[2]
        status, _, error = self.json_request("POST", endpoint + "/submit", {
            "approvalId": approval["id"], "requestId": first["id"],
        })
        self.assertEqual((status, error["error"]["code"]), (502, "usage_unknown"))
        second = self.json_request("POST", endpoint + "/preview", {
            "approvalId": approval["id"], "requirement": "把标题改为「不可继续」",
        })[2]
        status, _, error = self.json_request("POST", endpoint + "/submit", {
            "approvalId": approval["id"], "requestId": second["id"],
        })
        self.assertEqual(status, 422)
        self.assertIn("未结算", error["error"]["message"])
        self.assertTrue(self.json_request("GET", "/model/status")[2]["ticketLive"]["hasUnsettledRequest"])

        self.close_server()
        confirm = Mock(return_value=True)
        sender = Mock(side_effect=ticket_model_response)
        self.start_server(ticket_live_send=sender, ticket_live_confirm=confirm)
        _, other_run = self.create_ticket_run()
        other_endpoint = f"/runs/{other_run['id']}/ticket-model/live"
        status, _, fresh = self.json_request("POST", other_endpoint + "/approvals", {
            "provider": "deepseek", "model": "deepseek-flash", "maxCalls": 1,
            "budgetMicroCny": 50_000, "scope": approval["scope"],
        })
        self.assertEqual(status, 201)
        preview = self.json_request("POST", other_endpoint + "/preview", {
            "approvalId": fresh["id"], "requirement": "把标题改为「重启后」",
        })[2]
        status, _, blocked = self.json_request("POST", other_endpoint + "/submit", {
            "approvalId": fresh["id"], "requestId": preview["id"],
        })
        self.assertEqual(status, 422)
        self.assertEqual(blocked["error"]["code"], "budget_exhausted")
        self.assertEqual(blocked["error"]["reason"], "unsettled_usage")
        self.assertIn("未结算", blocked["error"]["message"])
        confirm.assert_not_called()
        sender.assert_not_called()
        record = self.json_request("GET", other_endpoint + "/approvals/" + fresh["id"])[2]
        self.assertEqual((record["calls"], record["spentMicroCny"]), (0, 0))

    def test_approval_and_confirmation_never_enable_cloud_dispatch(self):
        project, contract, _ = self.create_run()
        _, _, approval = self.json_request("POST", "/api/model/approvals", {
            "projectId": project["id"], "model": "deepseek-flash", "maxCalls": 5, "budgetMicroCny": 50000,
            "scope": ["requirement", "operation_names", "tool_definitions"],
        })
        target = {"approvalId": approval["id"], "contractId": contract["id"], "requestKey": "offline-only"}
        status, headers, preview = self.json_request("POST", "/api/model/preview", {**target, "instruction": "B"})
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        request = {**target, "requirement": "B", "mode": "live", "confirmation": preview["confirmation"]}
        status, _, error = self.json_request("POST", f"/api/projects/{project['id']}/runs", request)
        self.assertEqual(status, 409)
        self.assertIn("尚未接入", error["error"]["message"])
        _, _, record = self.json_request("GET", f"/api/model/approvals/{approval['id']}")
        self.assertEqual(record["calls"], 0)
        self.assertNotIn(preview["confirmation"], json.dumps(record))

    def test_live_http_does_not_accept_browser_authorization_or_expose_transport_errors(self):
        project, contract, _ = self.create_run()
        policy = {"projectId": project["id"], "mode": "live", "model": "deepseek-flash", "maxCalls": 2,
                  "budgetMicroCny": 50000, "scope": ["requirement", "operation_names", "tool_definitions"]}
        self.assertEqual(self.json_request("POST", "/api/model/approvals", policy)[0], 409)
        self.close_server()
        attempts = []

        def timeout(payload):
            attempts.append(payload)
            raise TimeoutError("private")

        confirmations = iter([False, True])
        self.start_server(live_send=timeout, terminal_confirm=lambda *args: next(confirmations))
        live = self.json_request("GET", "/api/model/status")[2]["live"]
        self.assertTrue(live["canStart"])
        _, _, approval = self.json_request("POST", "/api/model/approvals", policy)
        target = {"approvalId": approval["id"], "contractId": contract["id"], "requestKey": "paid"}
        for expected in (409, 502):
            _, _, preview = self.json_request("POST", "/api/model/preview", {
                **target, "instruction": live["instructions"]["design"]})
            status, _, error = self.json_request("POST", f"/api/projects/{project['id']}/runs", {
                **target, "requirement": live["instructions"]["design"], "mode": "live",
                "confirmation": preview["confirmation"], "terminalApproved": True})
            self.assertEqual(status, expected)
        self.assertIn("用量未知", error["error"]["message"])
        self.assertNotIn("private", str(error))
        self.assertEqual(len(attempts), 1)
        progress = self.json_request("GET", "/api/model/status")[2]["live"]
        self.assertFalse(progress["canStart"])
        self.assertIsNone(progress["runId"])
        self.assertFalse(progress["canContinue"])
        self.assertNotIn(approval["id"], str(progress))

    def test_live_approval_rejects_unapproved_scope_and_model(self):
        status, _, project = self.json_request("POST", "/projects", {"name": "文档管理"})
        self.assertEqual(status, 201)
        base = {"projectId": project["id"], "maxCalls": 1, "budgetMicroCny": 50000,
                "scope": ["requirement", "operation_names", "tool_definitions"]}
        for patch, message in (({"model": "other"}, "模型"),
                               ({"model": "deepseek-flash", "scope": ["raw_contract"]}, "外发范围")):
            status, _, error = self.json_request("POST", "/model/approvals", {**base, **patch})
            self.assertEqual(status, 400)
            self.assertIn(message, error["error"]["message"])

    def test_errors_are_explicit_and_do_not_expose_database_details(self):
        status, _, body = self.json_request("GET", "/runs/run-missing")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "not_found")
        self.assertNotIn("sqlite", json.dumps(body).lower())

        _, _, run = self.create_run()
        status, _, body = self.json_request(
            "POST", f"/runs/{run['id']}/decisions",
            {"decisionId": "layout-choice", "version": 0, "choice": "B"},
        )
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["code"], "conflict")


if __name__ == "__main__":
    unittest.main()
