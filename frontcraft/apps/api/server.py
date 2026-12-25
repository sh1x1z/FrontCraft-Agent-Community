"""Dependency-free local HTTP adapter for the M2 task runtime."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from difflib import unified_diff
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from pathlib import Path
from threading import Condition
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from engine.design_agent import BudgetExceeded
from engine.live_policy import MODEL, MAX_CALLS, BUDGET, SCOPE, LIVE_INSTRUCTIONS, UsageUnknown
from engine.task_runtime import RuntimeConflict, RuntimeNotFound, SettledTicketFailure, TaskRuntime
from engine.ticket_live_policy import TicketBudgetBlocked
from engine.ticket_model import TicketModelConflict
from engine.page_spec import PageSpecError
from generator.samples import sample_documents
from generator import document_files
from generator.migration_drill import ticket_project_files
from generator.vue_generator import render_vue_page
from runner.browser import BrowserCheck
from runner.build import DockerBuild
from runner.page_spec_browser import PageSpecBrowserCheck
from engine.synthetic_tickets import get_ticket, list_tickets
from engine.provider_config import load_provider_config


class _RuntimeServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], runtime: TaskRuntime, owns_runtime: bool, web_root: Path | None):
        self.web_root = web_root
        self.runtime = runtime
        self.owns_runtime = owns_runtime
        self.event_updates = Condition()
        self.stopping = False
        super().__init__(address, TaskApiHandler)

    def server_close(self) -> None:
        with self.event_updates:
            self.stopping = True
            self.event_updates.notify_all()
        try:
            super().server_close()
        finally:
            if self.owns_runtime:
                self.runtime.close()
                self.owns_runtime = False


class TaskApiHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _RuntimeServer

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def _allow_local_request(self) -> bool:
        # The development proxy preserves the browser's Host, including its port.
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin")
        site = self.headers.get("Sec-Fetch-Site")
        if (host.partition(":")[0] in {"127.0.0.1", "localhost", self.server.server_address[0]}
                and (origin is None or origin == f"http://{host}")
                and site not in {"cross-site", "same-site"}):
            return True
        self._send_json(HTTPStatus.FORBIDDEN, {"error": {"code": "forbidden", "message": "仅允许本机同源访问"}})
        return False

    def do_GET(self) -> None:
        if not self._allow_local_request():
            return
        try:
            if self.server.web_root and self._serve_workbench(self.server.web_root):
                return
            parts, query = self._route()
            if parts == ["tickets"]:
                self._send_json(HTTPStatus.OK, list_tickets(query))
                return
            if len(parts) == 2 and parts[0] == "tickets":
                if query:
                    raise ValueError("工单详情不接受查询参数")
                ticket = get_ticket(unquote(parts[1]))
                if ticket is None:
                    raise RuntimeNotFound("ticket")
                self._send_json(HTTPStatus.OK, ticket)
                return
            if parts == ["model", "status"]:
                runtime = self.server.runtime
                try:
                    provider = load_provider_config()
                    provider_status = {
                        "available": True,
                        "provider": provider.provider,
                        "model": provider.model,
                        "protocol": provider.protocol,
                        "credentialConfigured": bool(os.environ.get(provider.api_key_env, "").strip()),
                    }
                except ValueError:
                    provider_status = {
                        "available": False,
                        "provider": os.environ.get("FRONTCRAFT_PROVIDER", "deepseek").strip().lower() or "deepseek",
                        "model": None,
                        "protocol": None,
                        "credentialConfigured": False,
                    }
                self._send_json(HTTPStatus.OK, {"reviewMaxCalls": MAX_CALLS, "live": {
                    "available": runtime.live_enabled, **runtime.live_progress(), "requiresApproval": True,
                    "model": MODEL, "maxCalls": 2,
                    "budgetMicroCny": BUDGET, "scope": list(SCOPE), "instructions": LIVE_INSTRUCTIONS},
                    "ticketLive": runtime.ticket_live_progress(), "provider": provider_status})
                return
            if len(parts) == 3 and parts[:2] == ["model", "approvals"]:
                self._send_json(HTTPStatus.OK, self.server.runtime.live_approval(parts[2]))
                return
            if len(parts) == 5 and parts[0] == "runs" and parts[2:] == ["ticket-model", "live", "latest"] and not query:
                self._send_json(HTTPStatus.OK, self.server.runtime.latest_ticket_live_request(parts[1]))
                return
            if (len(parts) == 8 and parts[0] == "runs" and parts[2:5] == ["ticket-model", "live", "approvals"]
                    and parts[6] == "results" and not query):
                self._send_json(HTTPStatus.OK, self.server.runtime.ticket_live_result(parts[1], parts[5], parts[7]))
                return
            if (len(parts) == 8 and parts[0] == "runs" and parts[2:5] == ["ticket-model", "live", "approvals"]
                    and parts[6] == "previews"):
                self._send_json(HTTPStatus.OK, self.server.runtime.ticket_live_preview_for_run(
                    parts[1], parts[5], parts[7]
                ))
                return
            if len(parts) == 6 and parts[0] == "runs" and parts[2:5] == ["ticket-model", "live", "approvals"]:
                self._send_json(HTTPStatus.OK, self.server.runtime.ticket_live_approval_for_run(parts[1], parts[5]))
                return
            if len(parts) == 2 and parts[0] == "checks":
                self._send_json(HTTPStatus.OK, self.server.runtime.build_check(parts[1]))
                return
            if len(parts) == 2 and parts[0] == "browser-checks":
                self._send_json(HTTPStatus.OK, self.server.runtime.browser_check(parts[1]))
                return
            if len(parts) == 3 and parts[0] == "projects" and parts[2] == "page-specs":
                self._send_json(HTTPStatus.OK, self.server.runtime.page_spec_versions(parts[1]))
                return
            if len(parts) == 2 and parts[0] == "page-specs":
                self._send_json(HTTPStatus.OK, self.server.runtime.page_spec_version_by_id(parts[1]))
                return
            if len(parts) == 3 and parts[0] == "page-specs" and parts[2] == "checks":
                self._send_json(HTTPStatus.OK, self.server.runtime.page_spec_check_history(parts[1]))
                return
            if len(parts) == 2 and parts[0] == "page-spec-checks":
                self._send_json(HTTPStatus.OK, self.server.runtime.page_spec_check(parts[1]))
                return
            if len(parts) == 2 and parts[0] == "revisions":
                revision = self.server.runtime.revision(parts[1])
                diff = ""
                if revision["parentId"]:
                    parent = self.server.runtime.revision(revision["parentId"])
                    diff = "\n".join(unified_diff(
                        render_vue_page(parent["spec"]).splitlines(), render_vue_page(revision["spec"]).splitlines(),
                        fromfile="a/src/App.vue", tofile="b/src/App.vue", n=0, lineterm="",
                    ))
                self._send_json(HTTPStatus.OK, {**revision, "sourceDiff": diff, "documents": sample_documents(),
                                                "buildChecks": self.server.runtime.build_history(parts[1]),
                                                "browserChecks": self.server.runtime.browser_history(parts[1])})
                return
            if len(parts) == 2 and parts[0] == "runs" and parts[1] != "events":
                self._send_json(HTTPStatus.OK, self.server.runtime.snapshot(parts[1]))
                return
            if len(parts) == 3 and parts[0] == "runs" and parts[2] == "events":
                follow = query.get("follow", ["0"])[0]
                if follow not in ("0", "1"):
                    raise ValueError("follow must be 0 or 1")
                after = self._cursor(query.get("after", ["0"])[0])
                if follow == "1":
                    after = max(after, self._cursor(self.headers.get("Last-Event-ID", "0")))
                    self._follow_events(parts[1], after)
                else:
                    self._send_events(self.server.runtime.events(parts[1], after=after))
                return
            raise RuntimeNotFound("route")
        except Exception as error:
            self._handle_error(error)

    def _reject_ticket_mutation(self) -> bool:
        if not self._allow_local_request():
            return True
        parts, _ = self._route()
        if not parts or parts[0] != "tickets":
            return False
        self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {
            "error": {"code": "method_not_allowed", "message": "合成工单 API 仅支持 GET"},
        })
        return True

    def do_PUT(self) -> None:
        if not self._reject_ticket_mutation():
            self.send_error(HTTPStatus.NOT_IMPLEMENTED)

    def do_PATCH(self) -> None:
        if not self._reject_ticket_mutation():
            self.send_error(HTTPStatus.NOT_IMPLEMENTED)

    def do_DELETE(self) -> None:
        if not self._reject_ticket_mutation():
            self.send_error(HTTPStatus.NOT_IMPLEMENTED)

    def do_POST(self) -> None:
        try:
            # Closing with an unread body can reset the socket before the client receives 403.
            raw_body = self._read_body()
            if not self._allow_local_request():
                return
            parts, query = self._route()
            body = self._decode_json(raw_body)
            if parts and parts[0] == "tickets":
                self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {
                    "error": {"code": "method_not_allowed", "message": "合成工单 API 仅支持 GET"},
                })
                return
            if len(parts) == 3 and parts[0] == "page-specs" and parts[2] == "export":
                if (set(body) != {"runId", "checkId"} or query or self.headers.get_content_type() != "application/json"
                        or not all(isinstance(value, str) and value for value in body.values())):
                    raise ValueError("版本导出只接受 runId 与 checkId")
                files = self.server.runtime.export_page_spec(parts[1], body["runId"], body["checkId"])
                self._send_archive(files, f"tickets-{parts[1]}")
                return
            if len(parts) == 3 and parts[0] == "runs" and parts[2] in {"export", "ticket-export"}:
                if body or query or self.headers.get_content_type() != "application/json":
                    raise ValueError("导出仅接受空 JSON 对象，不接受路径、命令或其他参数")
                ticket = parts[2] == "ticket-export"
                revision, build = self.server.runtime.export_current_revision(parts[1], ticket=ticket)
                files = ticket_project_files(revision["spec"]) if ticket else document_files(revision["spec"])
                project_hash = hashlib.sha256(json.dumps(
                    files, sort_keys=True, ensure_ascii=False
                ).encode("utf-8")).hexdigest()
                if project_hash != build.get("projectHash"):
                    raise RuntimeConflict("构建报告与当前导出工程哈希不一致，请重新构建")
                self._send_archive(files, "tickets" if ticket else "documents")
                return
            if len(parts) == 3 and parts[0] == "revisions" and parts[2] in {"build", "ticket-build"}:
                if body or query or self.headers.get_content_type() != "application/json":
                    raise ValueError("构建检查仅接受空 JSON 对象，不接受路径、命令或其他参数")
                self._send_json(HTTPStatus.CREATED, self.server.runtime.check_build(parts[1], ticket=parts[2] == "ticket-build"))
                return
            if len(parts) == 3 and parts[0] == "revisions" and parts[2] == "browser":
                if body or query or self.headers.get_content_type() != "application/json":
                    raise ValueError("浏览器检查仅接受空 JSON 对象，不接受路径、命令或其他参数")
                self._send_json(HTTPStatus.CREATED, self.server.runtime.check_browser(parts[1]))
                return
            if parts == ["model", "approvals"]:
                if set(body) - {"mode"} != {"projectId", "model", "maxCalls", "budgetMicroCny", "scope"}:
                    raise ValueError("审批参数不完整或包含额外字段")
                approval = self.server.runtime.create_live_approval(
                    body["projectId"], body["model"], body["maxCalls"], body["budgetMicroCny"], body["scope"],
                    mode=body.get("mode", "review"))
                self._send_json(HTTPStatus.CREATED, approval)
                return
            if parts == ["model", "dismiss"]:
                if set(body) != {"approvalId", "confirmation"}:
                    raise ValueError("请指定要取消的预览")
                self.server.runtime.dismiss_preview(body["approvalId"], body["confirmation"])
                self._send_json(HTTPStatus.OK, {"dismissed": True})
                return
            if parts == ["model", "preview"]:
                if set(body) not in ({"approvalId", "instruction", "contractId", "requestKey"},
                                     {"approvalId", "instruction", "baseRevisionId"}):
                    raise ValueError("请指定设计或修改的预览范围")
                preview = self.server.runtime.preview_model(
                    body["approvalId"], body["instruction"], contract_id=body.get("contractId"),
                    request_key=body.get("requestKey"), base_id=body.get("baseRevisionId"))
                self._send_json(HTTPStatus.OK, preview)
                return
            if len(parts) == 4 and parts[0] == "runs" and parts[2] == "ticket-model":
                action = parts[3]
                if query or self.headers.get_content_type() != "application/json":
                    raise ValueError("工单模型操作仅接受 JSON 对象")
                if action == "preview" and set(body) - {"baseId"} == {"requirement"}:
                    if "baseId" in body and not isinstance(body["baseId"], str):
                        raise ValueError("baseId 必须为版本 ID")
                    self._send_json(HTTPStatus.CREATED, self.server.runtime.preview_ticket_model(
                        parts[1], body["requirement"], body.get("baseId"),
                    ))
                    return
                if action == "confirm" and set(body) == {"requestId", "review"}:
                    if not isinstance(body["requestId"], str) or not isinstance(body["review"], dict):
                        raise ValueError("请提供模拟请求 ID 与审阅回执")
                    self._send_json(HTTPStatus.OK, self.server.runtime.confirm_ticket_model(
                        parts[1], body["requestId"], review=body["review"],
                    ))
                    return
                actions = {"dismiss": self.server.runtime.dismiss_ticket_model,
                           "submit": self.server.runtime.submit_ticket_model,
                           "confirm": self.server.runtime.confirm_ticket_model}
                if action in actions and set(body) == {"requestId"} and isinstance(body["requestId"], str):
                    self._send_json(HTTPStatus.OK, actions[action](parts[1], body["requestId"]))
                    return
                raise ValueError("工单模型操作或参数无效")
            if len(parts) == 5 and parts[0] == "runs" and parts[2:4] == ["ticket-model", "live"]:
                action = parts[4]
                if query or self.headers.get_content_type() != "application/json":
                    raise ValueError("工单真实模型操作仅接受 JSON 对象")
                if action == "approvals" and set(body) == {"provider", "model", "maxCalls", "budgetMicroCny", "scope"}:
                    self._send_json(HTTPStatus.CREATED, self.server.runtime.create_ticket_live_approval(
                        parts[1], body["provider"], body["model"], body["maxCalls"],
                        body["budgetMicroCny"], body["scope"],
                    ))
                    return
                if action == "preview" and set(body) - {"baseId"} == {"approvalId", "requirement"}:
                    self._send_json(HTTPStatus.CREATED, self.server.runtime.preview_ticket_live_model(
                        parts[1], body["approvalId"], body["requirement"], body.get("baseId"),
                    ))
                    return
                if action == "submit" and set(body) == {"approvalId", "requestId"}:
                    self._send_json(HTTPStatus.OK, self.server.runtime.submit_ticket_live_model(
                        parts[1], body["approvalId"], body["requestId"],
                    ))
                    return
                if action == "confirm" and set(body) == {"approvalId", "requestId", "review"}:
                    if not isinstance(body["review"], dict) or not all(
                            isinstance(body[key], str) for key in ("approvalId", "requestId")):
                        raise ValueError("真实提案需要请求标识与审阅回执")
                    self._send_json(HTTPStatus.OK, self.server.runtime.confirm_ticket_live(
                        parts[1], body["approvalId"], body["requestId"], body["review"],
                    ))
                    return
                if action == "dismiss" and set(body) == {"approvalId", "requestId"}:
                    self.server.runtime.dismiss_ticket_live_model(
                        parts[1], body["approvalId"], body["requestId"],
                    )
                    self._send_json(HTTPStatus.OK, {"dismissed": True})
                    return
                raise ValueError("工单真实模型操作或参数无效")
            if len(parts) == 4 and parts[0] == "runs" and parts[2:] == ["page-spec-proposal", "confirm"]:
                if set(body) - {"baseId", "review"} != {"requirement", "spec"} or query:
                    raise ValueError("请确认需求与已审阅的 PageSpec")
                if "review" in body and not isinstance(body["review"], dict):
                    raise ValueError("审阅回执须为对象")
                self._send_json(HTTPStatus.OK, self.server.runtime.confirm_ticket_proposal(
                    parts[1], body["requirement"], body["spec"], body.get("baseId"), review=body.get("review"),
                ))
                return
            if len(parts) == 3 and parts[0] == "runs" and parts[2] == "page-spec-proposal":
                if set(body) not in ({"requirement"}, {"requirement", "baseId"}) or query:
                    raise ValueError("离线提案只接受 requirement 和可选 baseId")
                self._send_json(HTTPStatus.OK, self.server.runtime.offline_ticket_proposal(
                    parts[1], body["requirement"], body.get("baseId"),
                ))
                return
            if len(parts) == 3 and parts[0] == "projects" and parts[2] == "page-specs":
                if set(body) != {"requirement", "spec"} or query:
                    raise ValueError("PageSpec 版本仅接受 requirement 与 spec")
                self._send_json(HTTPStatus.CREATED, self.server.runtime.save_page_spec_version(
                    parts[1], body["requirement"], body["spec"]
                ))
                return
            if len(parts) == 3 and parts[0] == "page-specs" and parts[2] == "restore":
                if set(body) != {"projectId"} or query:
                    raise ValueError("恢复 PageSpec 只接受 projectId")
                self._send_json(HTTPStatus.CREATED, self.server.runtime.restore_page_spec_version(
                    body["projectId"], parts[1],
                ))
                return
            if len(parts) == 3 and parts[0] == "page-specs" and parts[2] == "revisions":
                if set(body) != {"projectId", "patch"} or query:
                    raise ValueError("PageSpec 文案修正仅接受 projectId 与 patch")
                self._send_json(HTTPStatus.CREATED, self.server.runtime.revise_page_spec_version(
                    body["projectId"], parts[1], body["patch"]
                ))
                return
            if len(parts) == 3 and parts[0] == "page-specs" and parts[2] == "check":
                if body or query or self.headers.get_content_type() != "application/json":
                    raise ValueError("PageSpec 门禁仅接受空 JSON 对象")
                self._send_json(HTTPStatus.CREATED, self.server.runtime.check_page_spec(parts[1]))
                return
            if parts == ["projects"]:
                self._send_json(HTTPStatus.CREATED, self.server.runtime.create_project(self._required(body, "name")))
                return
            if len(parts) == 3 and parts[0] == "projects" and parts[2] == "contracts":
                self._send_json(
                    HTTPStatus.CREATED,
                    self.server.runtime.import_contract(
                        parts[1], self._required(body, "document"), self._required(body, "mapping")
                    ),
                )
                return
            if len(parts) == 3 and parts[0] == "projects" and parts[2] == "runs":
                self._send_json(
                    HTTPStatus.CREATED,
                    self.server.runtime.start_run(
                        parts[1], self._required(body, "contractId"), self._required(body, "requirement"),
                        self._required(body, "requestKey"), mode=body.get("mode"),
                        approval_id=body.get("approvalId"), confirmation=body.get("confirmation"),
                    ),
                )
                return
            if len(parts) == 3 and parts[0] == "runs" and parts[2] == "revisions":
                if set(body) not in ({"baseRevisionId", "instruction"}, {"baseRevisionId", "restoreParent"},
                                     {"baseRevisionId", "instruction", "confirmation"}):
                    raise ValueError("Specify a base revision and exactly one change")
                snapshot = self.server.runtime.revise(
                    parts[1], body["baseRevisionId"], body.get("instruction"), body.get("restoreParent", False),
                    confirmation=body.get("confirmation"),
                )
                self._send_json(HTTPStatus.CREATED, snapshot)
                return
            if len(parts) == 3 and parts[0] == "runs" and parts[2] in {"decisions", "cancel"}:
                if parts[2] == "cancel":
                    if body:
                        raise ValueError("Cancellation requires an empty JSON object")
                    snapshot = self.server.runtime.cancel(parts[1])
                else:
                    snapshot = self.server.runtime.submit_decision(
                        parts[1], self._required(body, "decisionId"), self._required(body, "version"),
                        self._required(body, "choice"),
                    )
                with self.server.event_updates:
                    self.server.event_updates.notify_all()
                self._send_json(HTTPStatus.OK, snapshot)
                return
            raise RuntimeNotFound("route")
        except Exception as error:
            self._handle_error(error)

    def _send_archive(self, files: dict[str, str], page_name: str) -> None:
        archive = io.BytesIO()
        with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=9) as bundle:
            for name, content in sorted(files.items()):
                entry = ZipInfo(name, date_time=(2026, 12, 18, 0, 0, 0))
                entry.compress_type = ZIP_DEFLATED
                entry.external_attr = 0o100644 << 16
                bundle.writestr(entry, content.encode("utf-8"), compress_type=ZIP_DEFLATED, compresslevel=9)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", f'attachment; filename="frontcraft-{page_name}-b-split.zip"')
        self.send_header("Content-Length", str(archive.tell()))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(archive.getvalue())
        self.close_connection = True

    def _serve_workbench(self, root: Path) -> bool:
        path = urlsplit(self.path).path
        if path in {"/", "/index.html"}:
            file = root / "index.html"
            mime = "text/html"
        elif re.fullmatch(r"/assets/[a-zA-Z0-9_-]+\.(js|css)", path):
            file = root / path[1:]
            mime = "text/javascript" if file.suffix == ".js" else "text/css"
        else:
            return False
        file = file.resolve()
        if not file.is_relative_to(root) or not file.is_file():
            raise RuntimeNotFound("asset")
        self._send_bytes(HTTPStatus.OK, mime, file.read_bytes())
        return True

    def _route(self) -> tuple[list[str], dict[str, list[str]]]:
        parsed = urlsplit(self.path)
        parts = [part for part in parsed.path.split("/") if part]
        if parts[:1] == ["api"]:
            parts = parts[1:]
        return parts, parse_qs(parsed.query, keep_blank_values=True)

    def _read_body(self) -> bytes:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise ValueError("JSON body is required")
        try:
            length = int(raw_length)
        except ValueError as error:
            raise ValueError("Content-Length must be an integer") from error
        if length < 0 or length > 4 * 1024 * 1024:
            raise ValueError("JSON body is too large")
        return self.rfile.read(length)

    @staticmethod
    def _decode_json(raw_body: bytes) -> dict[str, Any]:
        try:
            value = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Invalid JSON body") from error
        if not isinstance(value, dict):
            raise ValueError("JSON body must be an object")
        return value

    @staticmethod
    def _required(body: dict[str, Any], key: str) -> Any:
        if key not in body:
            raise ValueError(f"Missing field: {key}")
        return body[key]

    def _send_json(self, status: HTTPStatus, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send_bytes(status, "application/json", payload)

    def _send_bytes(self, status: HTTPStatus, mime: str, payload: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        if mime == "application/json":
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)
        self.close_connection = True

    @staticmethod
    def _cursor(raw: str) -> int:
        if not raw.isascii() or not raw.isdecimal() or int(raw) > 2**63 - 1:
            raise ValueError("Invalid event cursor")
        return int(raw)

    @staticmethod
    def _event_bytes(events: list[dict[str, Any]]) -> bytes:
        return "".join(
            f"id: {event['seq']}\n"
            f"event: {event['kind']}\n"
            f"data: {json.dumps(event, ensure_ascii=False, separators=(',', ':'))}\n\n"
            for event in events
        ).encode("utf-8")

    def _event_headers(self, length: int | None = None) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def _send_events(self, events: list[dict[str, Any]]) -> None:
        payload = self._event_bytes(events)
        self._event_headers(len(payload))
        self.wfile.write(payload)

    def _follow_events(self, run_id: str, after: int) -> None:
        # Validate the run before sending 200. Never hold the condition during socket I/O.
        initial = self.server.runtime.snapshot(run_id)
        try:
            self._event_headers()
            # Flush the headers through development proxies before waiting for an event.
            if initial["status"] == "waiting_decision" and after >= initial["lastEventSeq"]:
                self.wfile.write(b": connected\n\n")
            while True:
                with self.server.event_updates:
                    if self.server.stopping:
                        return
                    snapshot = self.server.runtime.snapshot(run_id)
                    events = self.server.runtime.events(run_id, after)
                    if not events and snapshot["status"] == "waiting_decision":
                        if self.server.event_updates.wait(timeout=10):
                            continue
                        if self.server.stopping:
                            return
                if events:
                    self.wfile.write(self._event_bytes(events))
                    after = events[-1]["seq"]
                if snapshot["status"] != "waiting_decision":
                    return
                if not events:
                    self.wfile.write(b": keep-alive\n\n")
        except ConnectionError:
            # Browsers close the subscription on navigation or when switching tasks.
            self.close_connection = True

    def _handle_error(self, error: Exception) -> None:
        if isinstance(error, RuntimeNotFound) or isinstance(error, KeyError):
            status, code, message = HTTPStatus.NOT_FOUND, "not_found", "资源不存在"
        elif isinstance(error, (RuntimeConflict, TicketModelConflict)):
            status, code, message = HTTPStatus.CONFLICT, "conflict", str(error)
        elif isinstance(error, UsageUnknown):
            status, code, message = HTTPStatus.BAD_GATEWAY, "usage_unknown", str(error)
        elif isinstance(error, BudgetExceeded):
            status, code, message = HTTPStatus.UNPROCESSABLE_ENTITY, "budget_exhausted", str(error)
        elif isinstance(error, PageSpecError):
            unresolved: dict[str, Any] = {
                "path": error.path,
                "message": str(error),
                "suggestion": "请补充或修正此映射后重新提交契约。",
            }
            if error.status_values is not None:
                unresolved["statusValues"] = error.status_values
            self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {
                "error": {"code": "unresolved_mapping", "message": "契约映射尚有未决项"},
                "unresolved": [unresolved],
            })
            return
        elif isinstance(error, (ValueError, TypeError)):
            status, code, message = HTTPStatus.BAD_REQUEST, "invalid_request", str(error)
        else:
            status, code, message = HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "任务服务处理失败"
        detail = {"code": code, "message": message}
        if isinstance(error, (TicketBudgetBlocked, SettledTicketFailure)):
            detail["reason"] = error.reason
        self._send_json(status, {"error": detail})

    def log_message(self, format: str, *args: object) -> None:
        return


def create_server(runtime_or_path: TaskRuntime | str | Path, host: str = "127.0.0.1", port: int = 0,
                  *, web_root: Path | None = None, live_send=None, terminal_confirm=None, ticket_live_send=None,
                  ticket_live_provider=None, ticket_live_model=None, ticket_live_confirm=None, ticket_budget=None,
                  build_cache: Path | None = None, browser_cache: Path | None = None,
                  browser_evidence: Path | None = None, playwright_path: Path | None = None,
                  page_spec_browser_runner=None) -> ThreadingHTTPServer:
    """Create a stopped local server; the caller owns its lifecycle."""
    existing = isinstance(runtime_or_path, TaskRuntime)
    if build_cache is not None and existing:
        raise ValueError("已有运行时请在初始化时配置构建运行器")
    if ticket_live_send is not None and existing:
        raise ValueError("已有运行时请在初始化时配置工单真实 transport")
    browser_paths = (browser_cache, browser_evidence, playwright_path)
    configure_browser = any(path is not None for path in browser_paths)
    if configure_browser and (existing or any(path is None for path in browser_paths)):
        raise ValueError("浏览器运行器需要同时配置缓存、证据目录和 Playwright 路径；已有运行时请在初始化时配置")
    live_enabled = live_send is not None or (existing and runtime_or_path.live_enabled)
    browser_enabled = configure_browser or (existing and runtime_or_path.browser_enabled)
    if browser_enabled and (host != "127.0.0.1" or live_enabled):
        raise ValueError("浏览器检查仅允许本机 127.0.0.1，不能与真实验收同时启用")
    build_enabled = build_cache is not None or (existing and runtime_or_path.build_enabled)
    ticket_live_enabled = ticket_live_send is not None or (existing and runtime_or_path.ticket_live_enabled)
    if ticket_live_enabled and (browser_enabled or build_enabled):
        raise ValueError("工单真实调用不能与构建或浏览器模式同时启用")
    if host != "127.0.0.1" and live_enabled:
        raise ValueError("真实验收仅允许 127.0.0.1")
    if build_enabled and (host != "127.0.0.1" or live_enabled):
        raise ValueError("隔离构建仅允许本机 127.0.0.1，不能与真实验收同时启用")
    if existing:
        runtime, owns_runtime = runtime_or_path, False
    else:
        runner = DockerBuild(build_cache) if build_cache is not None else None
        browser = BrowserCheck(browser_cache, browser_evidence, playwright_path) if configure_browser else None
        page_browser = page_spec_browser_runner
        if page_browser is None and configure_browser:
            page_browser = PageSpecBrowserCheck(browser_cache, browser_evidence, playwright_path)
        runtime, owns_runtime = TaskRuntime(runtime_or_path, live_send=live_send, terminal_confirm=terminal_confirm,
                                            ticket_live_send=ticket_live_send,
                                            ticket_live_provider=ticket_live_provider,
                                            ticket_live_model=ticket_live_model,
                                            ticket_live_confirm=ticket_live_confirm, ticket_budget=ticket_budget,
                                            build_runner=runner, browser_runner=browser,
                                            page_spec_browser_runner=page_browser), True
    return _RuntimeServer((host, port), runtime, owns_runtime, web_root.resolve() if web_root else None)
