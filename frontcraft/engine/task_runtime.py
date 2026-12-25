"""Persistent local task runtime for the documents workbench."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, RLock
from typing import Any

from engine.contracts import parse_openapi_contract
from engine.page_spec import build_page_spec
from engine.design_agent import DesignAgent, FixedAdapter, ModelAdapter
from engine.responses_adapter import (
    ResponsesAdapter, TicketDecisionConflict, ToolCallShapeError, build_live_ticket_request, build_request,
)
from engine.live_policy import MODEL, INPUT_LIMIT, OUTPUT_LIMIT, ReviewLedger, UsageUnknown
from engine.ticket_model import TicketModelLedger, ticket_model_response
from engine.ticket_live_policy import (
    TICKET_LIVE_MAX_BUDGET, TICKET_LIVE_MAX_CALLS, TICKET_LIVE_SCOPE, TicketLiveLedger,
)
from engine.delivery_evidence import summarize_delivery_evidence
from engine.trusted_ticket import ticket_inputs
from generator.migration_drill import ticket_project_files, ticket_project_hash
from engine.natural_language_spec import (
    OfflineTicketAdapter, PageSpecProposal, build_ticket_page_spec, ticket_proposal_for_spec,
    ticket_copy_changes, ticket_observation, ticket_proposal_from_call, validate_ticket_page_spec,
    ticket_scope_violation,
)
from engine.ticket_change_review import summarize_ticket_changes


_TICKET_BUILD_SUITE = "tickets-build-v1"
_PAGE_SPEC_SUITE = "ticket-page-spec-v2"

_MODE_LABEL = {"fixed": "固定响应", "simulated": "模拟模型", "review": "离线审批演练", "live": "DeepSeek 真实验收"}


class SettledTicketFailure(ValueError):
    """Only expose fixed diagnostics after the ledger has accepted usage."""

    def __init__(self, cause):
        self.reason = "settled_invalid_result"
        if isinstance(cause, TicketDecisionConflict):
            self.reason = "settled_decision_conflict"
        elif isinstance(cause, ToolCallShapeError):
            self.reason = "settled_tool_shape"
        super().__init__("本地用量已结算，模型结果未通过校验，未生成有效提案。请勿重发。")


class RuntimeConflict(ValueError):
    """A decision cannot be applied to the current run checkpoint."""


class RuntimeNotFound(KeyError):
    """A project, contract, run, or revision does not exist."""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load(value: str | None) -> Any:
    return None if value is None else json.loads(value)


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _hash(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _synchronized(method):
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    wrapper.__name__ = method.__name__
    wrapper.__doc__ = method.__doc__
    return wrapper


class TaskRuntime:
    """Store and advance local design runs without a built-in network transport."""

    def __init__(self, db_path: str | Path, *, adapter: ModelAdapter | None = None,
                 simulation_adapter: ResponsesAdapter | None = None, live_send=None, terminal_confirm=None,
                 ticket_model_transport=None, ticket_live_send=None, ticket_live_provider=None,
                 ticket_live_model=None, ticket_live_confirm=None, ticket_budget=None,
                 build_runner=None, browser_runner=None, page_spec_browser_runner=None):
        if (live_send is None) != (terminal_confirm is None):
            raise ValueError("真实发送必须同时提供终端确认")
        self._live_send = live_send
        self._terminal_confirm = terminal_confirm
        if ticket_model_transport is not None and not callable(ticket_model_transport):
            raise ValueError("工单模型 transport 必须可调用")
        self._ticket_model_transport = ticket_model_transport
        self._ticket_live_send = ticket_live_send
        if ticket_live_send is not None and (ticket_live_provider is not None or ticket_live_model is not None):
            if not isinstance(ticket_live_provider, str) or not ticket_live_provider.strip():
                raise ValueError("工单真实 transport 的供应商配置无效")
            if not isinstance(ticket_live_model, str) or not ticket_live_model.strip():
                raise ValueError("工单真实 transport 的模型配置无效")
        # A configured sender closes over its provider target. Never reuse its grants after restart.
        self._ticket_live_grants: set[str] = set()
        self._ticket_live_provider = ticket_live_provider
        self._ticket_live_model = ticket_live_model
        if ticket_live_confirm is not None and not callable(ticket_live_confirm):
            raise ValueError("工单真实终端确认必须可调用")
        self._ticket_live_confirm = ticket_live_confirm
        if ticket_live_send is not None and any(
                runner is not None for runner in (build_runner, browser_runner, page_spec_browser_runner)):
            raise ValueError("工单真实调用不能与构建或浏览器模式同时启用")
        self._prompt = Lock()
        self._check_lock = Lock()
        self._build_runner = build_runner
        self._browser_runner = browser_runner
        self._page_spec_browser_runner = page_spec_browser_runner
        if isinstance(adapter, ResponsesAdapter):
            raise ValueError("Responses adapters must not be configured as fixed responses")
        self.agent = DesignAgent(adapter if adapter is not None else FixedAdapter())
        self._simulation_adapter = simulation_adapter
        self._simulation_agent = DesignAgent(simulation_adapter) if simulation_adapter is not None else None
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self.connection = sqlite3.connect(self.db_path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._create_schema()
        self.ticket_models = TicketModelLedger(self.connection)
        self.ticket_live = TicketLiveLedger(self.connection, ticket_budget)
        self.reviews = ReviewLedger(self.connection)

    def close(self) -> None:
        with self._check_lock, self._lock:
            self.connection.close()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                active_revision_id TEXT,
                design_tokens TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS contracts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id),
                source_hash TEXT NOT NULL,
                schema_json TEXT NOT NULL,
                field_mapping_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id),
                contract_id TEXT NOT NULL REFERENCES contracts(id),
                requirement TEXT NOT NULL,
                request_key TEXT NOT NULL,
                status TEXT NOT NULL,
                mode TEXT NOT NULL,
                pending_decision_json TEXT,
                active_revision_id TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(project_id, request_key)
            );
            CREATE TABLE IF NOT EXISTS revisions (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES runs(id),
                parent_id TEXT,
                contract_id TEXT NOT NULL REFERENCES contracts(id),
                layout TEXT NOT NULL,
                spec_json TEXT NOT NULL,
                source_hash TEXT NOT NULL,
                mode TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS natural_page_versions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id),
                parent_id TEXT REFERENCES natural_page_versions(id),
                requirement TEXT NOT NULL,
                spec_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS natural_page_versions_by_project
                ON natural_page_versions(project_id, created_at, id);
            CREATE TABLE IF NOT EXISTS page_spec_runs (
                version_id TEXT PRIMARY KEY REFERENCES natural_page_versions(id),
                run_id TEXT NOT NULL REFERENCES runs(id)
            );
            CREATE TABLE IF NOT EXISTS page_spec_checks (
                seq INTEGER PRIMARY KEY,
                id TEXT NOT NULL UNIQUE,
                version_id TEXT NOT NULL REFERENCES natural_page_versions(id),
                report_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS page_spec_checks_by_version ON page_spec_checks(version_id, seq);
            CREATE TABLE IF NOT EXISTS build_checks (
                seq INTEGER PRIMARY KEY,
                id TEXT NOT NULL UNIQUE,
                revision_id TEXT NOT NULL REFERENCES revisions(id),
                report_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS build_checks_by_revision ON build_checks(revision_id, seq);
            CREATE TABLE IF NOT EXISTS browser_checks (
                seq INTEGER PRIMARY KEY,
                id TEXT NOT NULL UNIQUE,
                revision_id TEXT NOT NULL REFERENCES revisions(id),
                report_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS browser_checks_by_revision ON browser_checks(revision_id, seq);
            CREATE TABLE IF NOT EXISTS events (
                run_id TEXT NOT NULL REFERENCES runs(id),
                seq INTEGER NOT NULL,
                kind TEXT NOT NULL,
                summary TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(run_id, seq)
            );
            """
        )
        self.connection.commit()

    @_synchronized
    def create_project(self, name: str) -> dict[str, Any]:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Project name must not be empty")
        project = {
            "id": _id("project"),
            "name": name.strip(),
            "activeRevisionId": None,
            "designTokens": {},
            "createdAt": _now(),
        }
        self.connection.execute(
            "INSERT INTO projects(id, name, design_tokens, created_at) VALUES (?, ?, ?, ?)",
            (project["id"], project["name"], _json(project["designTokens"]), project["createdAt"]),
        )
        self.connection.commit()
        return project

    @_synchronized
    def import_contract(self, project_id: str, document: dict[str, Any], mapping: dict[str, Any]) -> dict[str, Any]:
        self._project_row(project_id)
        normalized = parse_openapi_contract(document)
        build_page_spec(normalized, mapping)
        contract = {
            "id": _id("contract"),
            "projectId": project_id,
            "sourceHash": _hash(document),
            "operationIds": sorted(normalized["operations"]),
            "schema": normalized,
            "mapping": mapping,
            "createdAt": _now(),
        }
        self.connection.execute(
            "INSERT INTO contracts(id, project_id, source_hash, schema_json, field_mapping_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                contract["id"], project_id, contract["sourceHash"], _json(normalized),
                _json(mapping), contract["createdAt"],
            ),
        )
        self.connection.commit()
        return contract

    @contextmanager
    def _capture_simulation(self, mode: str, run_id: str | None = None):
        calls = []
        if mode != "simulated":
            yield calls
            return
        if self._simulation_adapter is None:
            raise RuntimeConflict("当前服务未启用模拟模型，不能修改该任务")
        records = self._simulation_adapter.records
        start = len(records)
        try:
            try:
                yield calls
            finally:
                calls.extend({key: entry[key] for key in ("stage", "status", "inputTokens", "outputTokens")}
                             for entry in records[start:])
                del records[start:]
        except (ValueError, RuntimeError):
            if run_id is not None and calls:
                with self.connection:
                    self._append_event(run_id, "simulation.rejected", "模拟模型未生成新版本", {"simulatedCalls": calls})
            raise

    @property
    def build_enabled(self):
        return self._build_runner is not None

    @property
    def live_enabled(self):
        return self._live_send is not None

    @_synchronized
    def live_progress(self):
        progress = {"canStart": False, "runId": None, "canContinue": False}
        if not self.live_enabled:
            return progress
        owner = self.reviews.live_owner()
        if not owner:
            return {**progress, "canStart": True}
        approval = self.reviews.snapshot(owner)
        # A reservation survives a failed design even when no run was committed.
        run = self.connection.execute("""SELECT r.status, r.id, v.layout, r.active_revision_id=p.active_revision_id AS current
            FROM runs r JOIN projects p ON p.id=r.project_id LEFT JOIN revisions v ON v.id=r.active_revision_id
            WHERE r.id=? AND r.mode='live'""", (approval["runId"],)).fetchone()
        if not run:
            return progress
        editable = run["status"] == "succeeded" and run["current"] and run["layout"] == "split"
        return {"canStart": False, "runId": run["id"],
                "canContinue": approval["status"] == "active" and (run["status"] == "waiting_decision" or bool(editable))}

    def can_start_live(self):
        return self.live_progress()["canStart"]

    def _confirm_live(self, payload, binding, row, policy):
        if not self._prompt.acquire(blocking=False):
            raise RuntimeConflict("终端正在确认另一条请求")
        # Called once inside start_run/revise, before any SQLite write transaction.
        # Keep reads and dismissals responsive; the ledger rechecks state before reserving.
        self._lock.release()
        try:
            return self._terminal_confirm(payload, binding, row, policy)
        finally:
            self._lock.acquire()
            self._prompt.release()

    def _confirm_ticket_live(self, payload, approval, request):
        if not self._prompt.acquire(blocking=False):
            raise RuntimeConflict("终端正在确认另一条请求")
        self._lock.release()
        try:
            return self._ticket_live_confirm(payload, approval, request)
        finally:
            self._lock.acquire()
            self._prompt.release()

    @_synchronized
    def create_live_approval(self, project_id, model, max_calls, budget, scope, mode="review"):
        if mode == "live" and not self.live_enabled:
            raise RuntimeConflict("当前服务尚未接入真实发送，请手动启用")
        self._project_row(project_id)
        return self.reviews.create(project_id, model, max_calls, budget, scope, mode)

    @_synchronized
    def live_approval(self, approval_id):
        return self.reviews.snapshot(approval_id)

    @_synchronized
    def dismiss_preview(self, approval_id, confirmation):
        self.reviews.dismiss(approval_id, confirmation)

    @_synchronized
    def preview_model(self, approval_id, instruction, *, contract_id=None, request_key=None, base_id=None):
        approval = self.live_approval(approval_id)
        if approval["mode"] == "live" and not self.live_enabled:
            raise RuntimeConflict("当前服务未启用真实验收")
        if base_id is not None:
            if contract_id is not None or request_key is not None or not approval["runId"]:
                raise RuntimeConflict("审批与编辑任务不匹配")
            run = self._run_row(approval["runId"])
            if run["active_revision_id"] != base_id or self.revision(base_id)["layout"] != "split":
                raise RuntimeConflict("只能预览当前 B 版本的修改")
            binding = ["edit", run["id"], base_id]
        else:
            if (approval["runId"] or not isinstance(request_key, str) or not request_key.strip()
                    or self._contract_row(contract_id)["project_id"] != approval["projectId"]):
                raise RuntimeConflict("审批与项目或契约不匹配")
            binding = ["design", contract_id, request_key]
        return self.reviews.preview(approval_id, instruction, binding)

    @_synchronized
    def start_run(self, project_id: str, contract_id: str, requirement: str, request_key: str, *,
                  mode: str | None = None, approval_id: str | None = None, confirmation: str | None = None) -> dict[str, Any]:
        self._project_row(project_id)
        contract_row = self._contract_row(contract_id)
        if contract_row["project_id"] != project_id:
            raise RuntimeNotFound(contract_id)
        if not isinstance(requirement, str) or not requirement.strip():
            raise ValueError("Requirement must not be empty")
        if not isinstance(request_key, str) or not request_key.strip():
            raise ValueError("Request key must not be empty")

        if mode is None:
            mode = "simulated" if self._simulation_agent is not None else "fixed"
        if mode in ("review", "live"):
            approval = self.live_approval(approval_id) if approval_id else None
            if not approval or approval["projectId"] != project_id:
                raise RuntimeConflict("缺少有效的本项目审批")
            if mode == "live" and not self.live_enabled:
                raise RuntimeConflict("当前服务尚未接入真实发送，请手动启用")
            if approval["mode"] != mode:
                raise RuntimeConflict("审批模式不匹配")
        elif mode not in ("fixed", "simulated") or approval_id is not None or confirmation is not None:
            raise ValueError("未知模式或审批参数不匹配")
        elif mode == "simulated" and self._simulation_agent is None:
            raise RuntimeConflict("当前服务未启用模拟模型")

        existing = self.connection.execute(
            "SELECT id, mode, contract_id, requirement FROM runs WHERE project_id = ? AND request_key = ?",
            (project_id, request_key),
        ).fetchone()
        if existing is not None:
            if mode in ("review", "live") or existing["mode"] in ("review", "live"):
                if (existing["mode"] != mode or self.reviews.for_run(existing["id"]) != approval_id
                        or existing["contract_id"] != contract_id or existing["requirement"] != requirement.strip()):
                    raise RuntimeConflict("请求键与已审批任务不匹配")
            return self.snapshot(existing["id"])

        contract = _load(contract_row["schema_json"])
        mapping = _load(contract_row["field_mapping_json"])
        run_id = _id("run")
        if mode in ("review", "live"):
            agent = self.reviews.agent(approval_id, ["design", contract_id, request_key], confirmation, run_id,
                                       RuntimeConflict, confirm=self._confirm_live, live_send=self._live_send)
        else:
            agent = self._simulation_agent if mode == "simulated" else self.agent
        with self._capture_simulation(mode) as calls:
            specs, trace = agent.propose(requirement.strip(), contract, mapping)
        if mode == "live":
            recommendation = agent.adapter.records[-1]["recommendation"]
            trace[-1]["result"] += f" · 模型推荐 {recommendation}，B 仍为主线"
        created_at = _now()
        pending = {
            "id": "layout-choice",
            "kind": "select_layout",
            "version": 1,
            "options": ["A", "B"],
        }
        try:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO runs(id, project_id, contract_id, requirement, request_key, status, mode, pending_decision_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (run_id, project_id, contract_id, requirement.strip(), request_key, "waiting_decision", mode, _json(pending), created_at),
                )
                for spec in specs:
                    self.connection.execute(
                        "INSERT INTO revisions(id, run_id, contract_id, layout, spec_json, source_hash, mode, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (_id("revision"), run_id, contract_id, spec["layout"], _json(spec), _hash(spec), mode, created_at),
                    )
                self._append_event(run_id, "run.created", f"{_MODE_LABEL[mode]}任务已创建",
                                   {"mode": mode, "requestKey": request_key})
                self._append_event(run_id, "candidates.ready", "A/B 候选已生成", {
                    "layouts": [spec["layout"] for spec in specs], "toolCalls": trace,
                    **({"simulatedCalls": calls} if calls else {}),
                })
                self._append_event(run_id, "decision.waiting", "等待选择页面布局", {"decisionId": pending["id"], "version": pending["version"]})
        except sqlite3.IntegrityError:
            existing = self.connection.execute(
                "SELECT id FROM runs WHERE project_id = ? AND request_key = ?",
                (project_id, request_key),
            ).fetchone()
            if existing is None:
                raise
            return self.snapshot(existing["id"])
        return self.snapshot(run_id)

    @_synchronized
    def cancel(self, run_id: str) -> dict[str, Any]:
        run = self._run_row(run_id)
        if run["status"] == "cancelled":
            return self.snapshot(run_id)
        if run["status"] != "waiting_decision":
            raise RuntimeConflict("任务已完成，不能取消")
        with self.connection:
            self.connection.execute(
                "UPDATE runs SET status = 'cancelled', pending_decision_json = NULL WHERE id = ?",
                (run_id,),
            )
            self._append_event(run_id, "run.cancelled", "任务已取消，保留候选方案", {})
        return self.snapshot(run_id)

    @_synchronized
    def submit_decision(self, run_id: str, decision_id: str, version: int, choice: str) -> dict[str, Any]:
        run = self._run_row(run_id)
        pending = _load(run["pending_decision_json"])
        if run["status"] != "waiting_decision" or not isinstance(pending, dict):
            raise RuntimeConflict("Run is not waiting for a decision")
        if decision_id != pending["id"] or version != pending["version"] or choice not in {"A", "B"}:
            raise RuntimeConflict("Decision is stale or invalid")
        layout = "split" if choice == "B" else "table-drawer"
        revision = self.connection.execute(
            "SELECT * FROM revisions WHERE run_id = ? AND layout = ?",
            (run_id, layout),
        ).fetchone()
        if revision is None:
            raise RuntimeConflict("Selected candidate does not exist")
        with self.connection:
            self.connection.execute(
                "UPDATE runs SET status = ?, pending_decision_json = NULL, active_revision_id = ? WHERE id = ?",
                ("succeeded", revision["id"], run_id),
            )
            self.connection.execute(
                "UPDATE projects SET active_revision_id = ? WHERE id = ?",
                (revision["id"], run["project_id"]),
            )
            self._append_event(run_id, "decision.accepted", f"已选择 {choice} 布局", {"choice": choice, "revisionId": revision["id"]})
            self._append_event(run_id, "run.completed", f"{_MODE_LABEL[run['mode']]}任务已完成",
                               {"revisionId": revision["id"], "mode": run["mode"]})
        return self.snapshot(run_id)

    @_synchronized
    def revision(self, revision_id: str) -> dict[str, Any]:
        row = self.connection.execute("SELECT * FROM revisions WHERE id = ?", (revision_id,)).fetchone()
        if row is None:
            raise RuntimeNotFound(revision_id)
        return self._revision_view(row)

    @_synchronized
    def offline_ticket_proposal(self, run_id: str, requirement: str, base_id: str | None = None) -> dict[str, Any]:
        base = self._ticket_proposal_base(run_id, base_id)
        self._require_ticket_head(run_id, base_id)
        proposal = self._offline_ticket_candidate(requirement, base)
        view = self._ticket_proposal_view(base, proposal)
        view["review"] = self._ticket_review(run_id, base_id, base, requirement, view["changes"])
        return view

    def _ticket_proposal_view(self, base, proposal):
        changes = ticket_copy_changes(base, proposal.spec) if proposal.status == "ready" else []
        return {"status": proposal.status, "spec": proposal.spec, "question": proposal.question,
                "changes": changes, "changeReview": summarize_ticket_changes(changes)}

    def _ticket_review(self, run_id, base_id, base, requirement, changes, *, request_id=None, live=False):
        if not changes:
            return None
        revision_id = base_id if base_id is not None else self._run_row(run_id)["active_revision_id"]
        # This receipt compares reviewed content; it is not an authorization credential.
        mode = "ticket-live" if live else ("simulated" if request_id is not None else "offline")
        receipt = {"baseRevisionId": revision_id, "confirmation": _hash({
            "version": "ticket-copy-review-v1", "runId": run_id, "baseRevisionId": revision_id,
            "sourceHash": _hash(base), "requirement": requirement.strip(), "changes": changes,
            "mode": mode, "requestId": request_id,
        })}
        if live:
            receipt["mode"] = mode
        return receipt

    def _offline_ticket_candidate(self, requirement, base):
        return ticket_proposal_for_spec(requirement, base, OfflineTicketAdapter(base))

    def _require_ticket_version_scope(self, version_id):
        # Restoring a version creates a child without its own live request.
        lineage = self.connection.execute("""
            WITH RECURSIVE chain(id) AS (
                SELECT ?
                UNION
                SELECT v.parent_id FROM natural_page_versions v JOIN chain ON v.id = chain.id
                WHERE v.parent_id IS NOT NULL
            )
            SELECT v.requirement FROM chain JOIN natural_page_versions v ON v.id = chain.id
            JOIN ticket_live_versions live ON live.version_id = v.id
        """, (version_id,))
        if any(ticket_scope_violation(row["requirement"]) for row in lineage):
            raise RuntimeConflict("历史真实提案超出固定工单范围，仅可查看，请新建工单任务")

    def _ticket_proposal_base(self, run_id: str, base_id: str | None):
        run = self._run_row(run_id)
        if not self.ticket_delivery_eligible(run["active_revision_id"]):
            raise RuntimeConflict("仅当前固定合成工单 B 任务支持离线提案")
        if base_id is None:
            return self.revision(run["active_revision_id"])["spec"]
        version = self.page_spec_version(run["project_id"], base_id)
        if version["runId"] != run_id:
            raise RuntimeConflict("提案基准版本不属于当前工单任务")
        self._require_ticket_version_scope(base_id)
        return version["spec"]

    def _require_ticket_head(self, run_id, base_id):
        latest = self.connection.execute("""SELECT id FROM natural_page_versions JOIN page_spec_runs ON version_id = id
            WHERE run_id = ? ORDER BY created_at DESC, natural_page_versions.rowid DESC LIMIT 1""", (run_id,)).fetchone()
        if (latest["id"] if latest else None) != base_id:
            raise RuntimeConflict("提案基准已不是最新确认版本，请恢复交付后重新审阅")

    @_synchronized
    def preview_ticket_model(self, run_id, requirement, base_id=None):
        base = self._ticket_proposal_base(run_id, base_id)
        self._require_ticket_head(run_id, base_id)
        return self.ticket_models.preview(run_id, base_id, _hash(base), requirement, base)

    @_synchronized
    def dismiss_ticket_model(self, run_id, request_id):
        return self.ticket_models.dismiss(run_id, request_id)

    @_synchronized
    def submit_ticket_model(self, run_id, request_id):
        row = self.ticket_models.request(run_id, request_id)
        base = self._ticket_proposal_base(run_id, row["base_id"])
        self._require_ticket_head(run_id, row["base_id"])
        payload = self.ticket_models.reserve(run_id, request_id, _hash(base))
        response_source = self._ticket_model_transport or ticket_model_response
        adapter = ResponsesAdapter(MODEL, response_source)
        try:
            call = adapter.send_request(payload, "ticket_page_spec", ticket_context=True)
            document, mapping = ticket_inputs()
            proposal = ticket_proposal_from_call(parse_openapi_contract(document), mapping, call, base=base)
            result = {"requestId": request_id, "mode": "simulated", "status": proposal.status,
                      "spec": proposal.spec, "question": proposal.question}
        except (ValueError, RuntimeError):
            self._settle_ticket_model(request_id, adapter.records[-1])
            raise
        usage = self._settle_ticket_model(request_id, adapter.records[-1], result)
        proposal_view = self._ticket_proposal_view(base, proposal)
        changes = proposal_view["changes"]
        requirement = _load(payload["input"])["instruction"]
        review = self._ticket_review(run_id, row["base_id"], base, requirement, changes, request_id=request_id)
        return {**result, "changes": changes, "changeReview": proposal_view["changeReview"],
                "review": review, "usage": usage}

    @property
    def ticket_live_enabled(self):
        return self._ticket_live_send is not None

    @_synchronized
    def ticket_live_progress(self):
        return {
            "available": self.ticket_live_enabled,
            "provider": self._ticket_live_provider,
            "model": self._ticket_live_model,
            "maxCalls": 1 if self.ticket_live.budget else TICKET_LIVE_MAX_CALLS,
            "budgetMicroCny": TICKET_LIVE_MAX_BUDGET,
            "reservedMicroCny": self.ticket_live.reserve_amount,
            "scope": list(TICKET_LIVE_SCOPE),
            "requiresApproval": True,
            "terminalConfirmationConfigured": self._ticket_live_confirm is not None,
            "hasUnsettledRequest": self.ticket_live.has_unsettled_request(),
        }

    @_synchronized
    def create_ticket_live_approval(self, run_id, provider, model, max_calls, budget, scope):
        if not self.ticket_live_enabled:
            raise RuntimeConflict("当前服务尚未启用工单真实调用")
        if self._ticket_live_provider is not None and (
                provider != self._ticket_live_provider or model != self._ticket_live_model):
            raise RuntimeConflict("工单真实审批与服务端供应商预设不匹配")
        self._run_row(run_id)
        if self.ticket_live.budget and max_calls != 1:
            raise RuntimeConflict("组合预算需要单次审批")
        approval = self.ticket_live.create(run_id, provider, model, max_calls, budget, scope)
        self._ticket_live_grants.add(approval["id"])
        return approval

    def _ticket_reapproval_required(self, approval_id):
        return self._ticket_live_provider is not None and approval_id not in self._ticket_live_grants

    @_synchronized
    def ticket_live_approval(self, approval_id):
        return self.ticket_live.snapshot(approval_id)

    @_synchronized
    def ticket_live_approval_for_run(self, run_id, approval_id):
        approval = self.ticket_live.snapshot(approval_id)
        if approval["runId"] != run_id:
            raise RuntimeConflict("工单真实审批与任务不匹配")
        if self._ticket_reapproval_required(approval_id):
            approval["requiresReapproval"] = True
        return approval

    @_synchronized
    def latest_ticket_live_request(self, run_id):
        self._run_row(run_id)
        row = self.connection.execute("""
            SELECT id, approval_id FROM ticket_live_requests WHERE run_id = ?
            ORDER BY rowid DESC LIMIT 1
        """, (run_id,)).fetchone()
        if not row:
            return {"request": None, "approval": None, "recoverable": None}
        # Preview creation order must not mask an already paid, still applicable result.
        result = self.connection.execute("""
            SELECT r.id, r.approval_id FROM ticket_live_requests r
            JOIN ticket_live_attempts a ON a.request_id = r.id
            LEFT JOIN ticket_live_versions v ON v.request_id = r.id
            WHERE r.run_id = ? AND a.proposal_json IS NOT NULL AND a.usage_json IS NOT NULL
              AND v.version_id IS NULL AND r.base_id IS (
                SELECT id FROM natural_page_versions JOIN page_spec_runs ON version_id = id
                WHERE run_id = ? ORDER BY created_at DESC, natural_page_versions.rowid DESC LIMIT 1
              )
            ORDER BY a.rowid DESC LIMIT 1
        """, (run_id, run_id)).fetchone()

        def snapshot(request):
            return {"request": self.ticket_live_preview_for_run(run_id, request["approval_id"], request["id"]),
                    "approval": self.ticket_live_approval_for_run(run_id, request["approval_id"])}

        return {**snapshot(row), "recoverable": snapshot(result) if result else None}

    @_synchronized
    def ticket_live_preview_for_run(self, run_id, approval_id, request_id):
        preview = self.ticket_live.preview_snapshot(approval_id, request_id)
        if preview["runId"] != run_id:
            raise RuntimeConflict("工单真实预览与任务不匹配")
        return preview

    @_synchronized
    def preview_ticket_live_model(self, run_id, approval_id, requirement, base_id=None):
        if not self.ticket_live_enabled:
            raise RuntimeConflict("当前服务尚未启用工单真实调用")
        if self._ticket_reapproval_required(approval_id):
            raise RuntimeConflict("真实服务已重启，请重新审批")
        approval = self.ticket_live._row(approval_id)
        if approval["run_id"] != run_id:
            raise RuntimeConflict("工单真实审批与任务不匹配")
        base = self._ticket_proposal_base(run_id, base_id)
        self._require_ticket_head(run_id, base_id)
        payload = build_live_ticket_request(
            approval["model"], requirement, ticket_observation(base, requirement, include_existing_display=False)
        )
        return self.ticket_live.preview(approval_id, run_id, base_id, _hash(base), payload)

    @_synchronized
    def dismiss_ticket_live_model(self, run_id, approval_id, request_id):
        if not self.ticket_live_enabled:
            raise RuntimeConflict("当前服务尚未启用工单真实调用")
        row = self.ticket_live.request(approval_id, request_id)
        if row["run_id"] != run_id:
            raise RuntimeConflict("工单真实请求与任务不匹配")
        self.ticket_live.dismiss(approval_id, request_id)

    @_synchronized
    def submit_ticket_live_model(self, run_id, approval_id, request_id):
        if not self.ticket_live_enabled:
            raise RuntimeConflict("当前服务尚未启用工单真实调用")
        row = self.ticket_live.request(approval_id, request_id)
        if row["run_id"] != run_id:
            raise RuntimeConflict("工单真实请求与任务不匹配")
        base = self._ticket_proposal_base(run_id, row["base_id"])
        self._require_ticket_head(run_id, row["base_id"])
        if self._ticket_reapproval_required(approval_id):
            raise RuntimeConflict("真实服务已重启，请重新审批")
        binding = self.ticket_live.snapshot(approval_id)
        if self._ticket_live_provider is not None and (
                binding["provider"] != self._ticket_live_provider or binding["model"] != self._ticket_live_model):
            raise RuntimeConflict("服务配置已变化，请重新审批")
        if self._ticket_live_confirm is not None:
            self.ticket_live.check_budget(approval_id)
            if not self._confirm_ticket_live(json.loads(row["payload_json"]), binding, row):
                self.ticket_live.dismiss(approval_id, request_id)
                raise RuntimeConflict("终端未批准工单真实调用")
            self._require_ticket_head(run_id, row["base_id"])
        payload = self.ticket_live.reserve(approval_id, request_id, _hash(base))
        model = self.ticket_live._row(approval_id)["model"]
        adapter = ResponsesAdapter(model, self._ticket_live_send)
        try:
            call = adapter.send_request(payload, "ticket_page_spec", ticket_context=True)
            document, mapping = ticket_inputs()
            proposal = ticket_proposal_from_call(parse_openapi_contract(document), mapping, call, base=base)
            result = {"requestId": request_id, "mode": "ticket-live", "status": proposal.status,
                      "spec": proposal.spec, "question": proposal.question}
        except (ValueError, RuntimeError) as error:
            record = adapter.records[-1]
            if record["inputTokens"] is not None and record["outputTokens"] is not None:
                self.ticket_live.settle(approval_id, request_id, {
                    "inputTokens": record["inputTokens"], "outputTokens": record["outputTokens"],
                })
                raise SettledTicketFailure(error) from None
            raise UsageUnknown("工单真实调用用量未知，请核对供应商用量，不要重试") from None
        usage = {
            "inputTokens": adapter.records[-1]["inputTokens"],
            "outputTokens": adapter.records[-1]["outputTokens"],
        }
        self.ticket_live.settle(approval_id, request_id, usage, result)
        return self.ticket_live_result(run_id, approval_id, request_id)

    @_synchronized
    def ticket_live_result(self, run_id, approval_id, request_id):
        row = self.ticket_live.result(approval_id, request_id)
        if row["run_id"] != run_id:
            raise RuntimeConflict("工单真实结果与任务不匹配")
        base = self._ticket_proposal_base(run_id, row["base_id"])
        if _hash(base) != row["source_hash"]:
            raise RuntimeConflict("真实提案基准已变化")
        result = _load(row["proposal_json"])
        requirement = _load(_load(row["payload_json"])["input"])["instruction"]
        # Keep the model decision intact in the ledger, including for historical scoring.
        if result["status"] != "rejected" and ticket_scope_violation(requirement):
            result.update(status="rejected", spec=None, question=None, scopeBlocked=True)
        changes = ticket_copy_changes(base, result["spec"]) if result["status"] == "ready" else []
        review = self._ticket_review(run_id, row["base_id"], base, requirement, changes,
                                     request_id=request_id, live=True)
        return {**result, "changes": changes, "changeReview": summarize_ticket_changes(changes),
                "runId": run_id, "approvalId": approval_id, "baseId": row["base_id"],
                "versionId": self.ticket_live.confirmed_version(request_id),
                "review": review, "usage": _load(row["usage_json"])}

    @_synchronized
    def confirm_ticket_live(self, run_id, approval_id, request_id, review):
        result = self.ticket_live_result(run_id, approval_id, request_id)
        if result["status"] != "ready" or not result["review"] or review != result["review"]:
            raise RuntimeConflict("真实提案不可确认或审阅回执不匹配")
        project_id = self._run_row(run_id)["project_id"]
        row = self.ticket_live.result(approval_id, request_id)
        requirement = _load(_load(row["payload_json"])["input"])["instruction"]
        return self.save_page_spec_version(project_id, requirement, result["spec"], parent_id=result["baseId"],
                                           proposal_run_id=run_id, live_request_id=request_id)

    def _settle_ticket_model(self, request_id, record, result=None):
        usage = {key: record[key] for key in ("inputTokens", "outputTokens")}
        if usage["inputTokens"] is None or usage["outputTokens"] is None:
            raise UsageUnknown("模拟用量未知，请勿重试") from None
        if usage["inputTokens"] > INPUT_LIMIT or usage["outputTokens"] > OUTPUT_LIMIT:
            raise UsageUnknown("模拟用量超出预留，请勿重试") from None
        self.ticket_models.settle(request_id, usage, result)
        return usage

    @_synchronized
    def confirm_ticket_model(self, run_id, request_id, *, review=None):
        row, spec, version_id = self.ticket_models.result(run_id, request_id)
        project_id = self._run_row(run_id)["project_id"]
        requirement = _load(_load(row["payload_json"])["input"])["instruction"]
        if version_id is None or review is not None:
            base = self._ticket_proposal_base(run_id, row["base_id"])
            if _hash(base) != row["source_hash"]:
                raise RuntimeConflict("提案基准已变化，请重新审阅")
            if review is not None:
                changes = ticket_copy_changes(base, spec)
                expected = self._ticket_review(run_id, row["base_id"], base, requirement, changes, request_id=request_id)
                if review != expected:
                    raise RuntimeConflict("模拟提案审阅回执与当前差异不符，请重新审阅")
        if version_id is not None:
            return self.page_spec_version(project_id, version_id)
        return self.save_page_spec_version(project_id, requirement, spec, parent_id=row["base_id"],
                                           proposal_run_id=run_id, model_request_id=request_id)

    @_synchronized
    def confirm_ticket_proposal(self, run_id: str, requirement: str, spec: dict[str, Any],
                                base_id: str | None = None, *, review: dict | None = None) -> dict[str, Any]:
        base = self._ticket_proposal_base(run_id, base_id)
        proposal = self._offline_ticket_candidate(requirement, base)
        if proposal.status != "ready" or _json(proposal.spec) != _json(spec):
            raise RuntimeConflict("提案不可确认或审阅内容已改变，请重新生成")
        if review is not None:
            changes = ticket_copy_changes(base, proposal.spec)
            if review != self._ticket_review(run_id, base_id, base, requirement, changes):
                raise RuntimeConflict("提案审阅回执与当前差异不符，请重新审阅")
        project_id = self._run_row(run_id)["project_id"]
        existing = self.connection.execute(
            "SELECT id FROM natural_page_versions JOIN page_spec_runs ON version_id = id "
            "WHERE run_id = ? AND project_id = ? AND parent_id IS ? "
            "AND requirement = ? AND spec_json = ? ORDER BY natural_page_versions.rowid LIMIT 1",
            (run_id, project_id, base_id, requirement.strip(), _json(spec)),
        ).fetchone()
        if existing:
            return self.page_spec_version(project_id, existing["id"])
        return self.save_page_spec_version(project_id, requirement, spec, parent_id=base_id,
                                           proposal_run_id=run_id)

    @_synchronized
    def save_page_spec_proposal(self, project_id: str, requirement: str, proposal: PageSpecProposal,
                                *, parent_id: str | None = None) -> dict[str, Any]:
        if not isinstance(proposal, PageSpecProposal) or proposal.status != "ready" or proposal.spec is None:
            raise ValueError("仅可保存已生成的 PageSpec；澄清或拒绝结果不产生版本")
        return self.save_page_spec_version(project_id, requirement, proposal.spec, parent_id=parent_id)

    @_synchronized
    def save_page_spec_version(self, project_id: str, requirement: str, spec: dict[str, Any],
                               *, parent_id: str | None = None, proposal_run_id: str | None = None,
                               model_request_id: str | None = None, live_request_id: str | None = None) -> dict[str, Any]:
        project = self._project_row(project_id)
        run_id = None
        if not isinstance(requirement, str) or not requirement.strip():
            raise ValueError("PageSpec 需求不能为空")
        if ticket_scope_violation(requirement):
            raise RuntimeConflict("需求超出固定工单范围，不能保存部分修改")
        if not validate_ticket_page_spec(spec):
            raise ValueError("PageSpec 不符合固定合成工单 B 规格")
        if parent_id is not None:
            parent = self.connection.execute(
                "SELECT project_id, run_id FROM natural_page_versions LEFT JOIN page_spec_runs ON version_id = id "
                "WHERE id = ?", (parent_id,)
            ).fetchone()
            if parent is None or parent["project_id"] != project_id:
                raise RuntimeConflict("PageSpec 父版本不存在或属于其他项目")
            self._require_ticket_version_scope(parent_id)
            run_id = parent["run_id"]
        elif self.ticket_delivery_eligible(project["active_revision_id"]):
            run_id = self.connection.execute(
                "SELECT run_id FROM revisions WHERE id = ?", (project["active_revision_id"],)
            ).fetchone()["run_id"]
        version = {
            "id": _id("page-spec"), "projectId": project_id, "parentId": parent_id, "runId": run_id,
            "requirement": requirement.strip(), "spec": spec, "sourceHash": _hash(spec), "createdAt": _now(),
        }
        with self.connection:
            if proposal_run_id is not None:
                # Take the writer lock before comparing the head used by the proposal.
                self.connection.execute("BEGIN IMMEDIATE")
                run = self._run_row(proposal_run_id)
                if run_id != proposal_run_id or not self.ticket_delivery_eligible(run["active_revision_id"]):
                    raise RuntimeConflict("提案不属于当前固定合成工单 B 任务")
                if live_request_id is not None:
                    existing = self.ticket_live.confirmed_version(live_request_id)
                    if existing:
                        return self.page_spec_version(project_id, existing)
                self._require_ticket_head(run_id, parent_id)
            self.connection.execute(
                "INSERT INTO natural_page_versions(id, project_id, parent_id, requirement, spec_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (version["id"], project_id, parent_id, version["requirement"], _json(spec), version["createdAt"]),
            )
            if run_id:
                self.connection.execute("INSERT INTO page_spec_runs(version_id, run_id) VALUES (?, ?)",
                                        (version["id"], run_id))
            if model_request_id is not None:
                self.ticket_models.mark_confirmed(model_request_id, version["id"])
            if live_request_id is not None:
                version["fromLiveProposal"] = True
                self.connection.execute("INSERT INTO ticket_live_versions(request_id, version_id) VALUES (?, ?)",
                                        (live_request_id, version["id"]))
        return version

    @_synchronized
    def revise_page_spec_version(self, project_id: str, version_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        parent = self.page_spec_version(project_id, version_id)
        history = self.page_spec_check_history(version_id)
        if not history or history[-1]["result"] != "failed" or history[-1]["stage"] != "browser":
            raise RuntimeConflict("仅可在浏览器门禁失败后创建文案修正版")
        document, mapping = ticket_inputs()
        validated = build_ticket_page_spec(parse_openapi_contract(document), mapping, patch)
        spec = parent["spec"]
        spec["page"].update({field: validated["page"][field] for field in patch})
        return self.save_page_spec_version(
            project_id, f"{parent['requirement']}（用户确认的展示文案修正）", spec, parent_id=version_id,
        )

    @_synchronized
    def page_spec_version(self, project_id: str, version_id: str) -> dict[str, Any]:
        self._project_row(project_id)
        row = self.connection.execute(
            "SELECT *, EXISTS(SELECT 1 FROM ticket_live_versions WHERE version_id = natural_page_versions.id) AS from_live "
            "FROM natural_page_versions LEFT JOIN page_spec_runs ON version_id = id "
            "WHERE id = ? AND project_id = ?", (version_id, project_id)
        ).fetchone()
        if row is None:
            raise RuntimeNotFound(version_id)
        spec = _load(row["spec_json"])
        return {"id": row["id"], "projectId": row["project_id"], "parentId": row["parent_id"],
                "requirement": row["requirement"], "spec": spec, "sourceHash": _hash(spec),
                "runId": row["run_id"], "createdAt": row["created_at"],
                **({"fromLiveProposal": True} if row["from_live"] else {})}

    @_synchronized
    def page_spec_versions(self, project_id: str) -> list[dict[str, Any]]:
        self._project_row(project_id)
        rows = self.connection.execute(
            "SELECT id FROM natural_page_versions WHERE project_id = ? ORDER BY created_at, rowid", (project_id,)
        )
        return [self.page_spec_version(project_id, row["id"]) for row in rows]

    @_synchronized
    def restore_page_spec_version(self, project_id: str, version_id: str) -> dict[str, Any]:
        version = self.page_spec_version(project_id, version_id)
        return self.save_page_spec_version(
            project_id, f"恢复 PageSpec 版本 {version_id}", version["spec"], parent_id=version_id,
        )

    def check_page_spec(self, version_id: str) -> dict[str, Any]:
        if not self._check_lock.acquire(blocking=False):
            raise RuntimeConflict("已有构建或浏览器检查正在运行")
        try:
            with self._lock:
                row = self.connection.execute(
                    "SELECT project_id FROM natural_page_versions WHERE id = ?", (version_id,)
                ).fetchone()
                if row is None:
                    raise RuntimeNotFound(version_id)
                version = self.page_spec_version(row["project_id"], version_id)
                self._require_ticket_version_scope(version_id)
                if not validate_ticket_page_spec(version["spec"]):
                    raise RuntimeConflict("已保存 PageSpec 不再符合固定合成工单规格")
                source_hash = version["sourceHash"]

            if self._build_runner is None:
                build = {"result": "blocked", "stage": "disabled", "summary": "隔离运行器未启用，构建未执行"}
            else:
                try:
                    build = self._build_runner.build_ticket(version["spec"])
                    if build.get("result") == "passed":
                        expected = ticket_project_hash(ticket_project_files(version["spec"]))
                        if build.get("projectHash") != expected:
                            build = {"result": "blocked", "stage": "identity", "summary": "构建证据与生成工程不一致"}
                except Exception:
                    build = {"result": "blocked", "stage": "runner", "summary": "隔离构建未取得完整证据"}
            report = {"id": _id("page-check"), "versionId": version_id, "sourceHash": source_hash,
                      "suiteVersion": _PAGE_SPEC_SUITE,
                      "result": "blocked", "stage": "build", "build": build, "browser": None, "createdAt": _now()}
            if build.get("result") == "passed":
                if self._page_spec_browser_runner is None:
                    report["stage"] = "browser"
                    report["browser"] = {"result": "blocked", "stage": "disabled", "summary": "PageSpec 浏览器检查未启用"}
                else:
                    try:
                        browser = self._page_spec_browser_runner(
                            version["spec"], build_project_hash=build.get("projectHash")
                        )
                    except Exception:
                        browser = {"result": "blocked", "stage": "runner", "summary": "浏览器检查未取得完整证据"}
                    if browser.get("result") == "passed" and browser.get("projectHash") != build["projectHash"]:
                        browser = {"result": "blocked", "stage": "identity", "summary": "浏览器证据与构建工程不一致"}
                    report["browser"] = browser
                    browser_result = browser.get("result")
                    report["stage"] = "done" if browser_result == "passed" else "browser"
                    report["result"] = browser_result if browser_result in {"passed", "failed", "blocked"} else "failed"
            else:
                report["result"] = build.get("result") if build.get("result") in {"failed", "blocked"} else "failed"
            report["deliveryEvidence"] = summarize_delivery_evidence(
                version_id=version_id, source_hash=source_hash, suite_version=_PAGE_SPEC_SUITE,
                build=report["build"], browser=report["browser"],
            )
            with self._lock, self.connection:
                self.connection.execute(
                    "INSERT INTO page_spec_checks(id, version_id, report_json) VALUES (?, ?, ?)",
                    (report["id"], version_id, _json(report)),
                )
            return report
        finally:
            self._check_lock.release()

    @_synchronized
    def export_page_spec(self, version_id: str, run_id: str, check_id: str) -> dict[str, str]:
        run = self._run_row(run_id)
        if not self.ticket_delivery_eligible(run["active_revision_id"]):
            raise RuntimeConflict("仅当前合成工单 B 任务可导出版本")
        version = self.page_spec_version(run["project_id"], version_id)
        if version["runId"] != run_id:
            raise RuntimeConflict("验收版本不属于当前工单任务")
        self._require_ticket_version_scope(version_id)
        if self._check_lock.locked() or not validate_ticket_page_spec(version["spec"]):
            raise RuntimeConflict("检查正在运行或版本不再符合合成工单规格")
        latest = self.connection.execute(
            "SELECT id, report_json FROM page_spec_checks WHERE version_id = ? ORDER BY seq DESC LIMIT 1",
            (version_id,),
        ).fetchone()
        if not latest or latest["id"] != check_id:
            raise RuntimeConflict("请先完成该版本的最新验收")
        report = _load(latest["report_json"])
        expected = {"id": check_id, "versionId": version_id, "sourceHash": version["sourceHash"],
                    "suiteVersion": _PAGE_SPEC_SUITE, "result": "passed", "stage": "done"}
        if any(report.get(key) != value for key, value in expected.items()):
            raise RuntimeConflict("当前版本缺少有效的验收报告")
        expected_evidence = summarize_delivery_evidence(
            version_id=version_id, source_hash=version["sourceHash"], suite_version=_PAGE_SPEC_SUITE,
            build=report.get("build"), browser=report.get("browser"),
        )
        if report.get("deliveryEvidence") != expected_evidence:
            raise RuntimeConflict("交付证据摘要缺失或已失效，请重新验收")
        files = ticket_project_files(version["spec"])
        project_hash = ticket_project_hash(files)
        for stage in ("build", "browser"):
            evidence = report.get(stage)
            if (not isinstance(evidence, dict) or evidence.get("result") != "passed"
                    or evidence.get("projectHash") != project_hash):
                raise RuntimeConflict("工程与构建或浏览器证据不符，请重新验收")
        return files

    @_synchronized
    def page_spec_check(self, check_id: str) -> dict[str, Any]:
        row = self.connection.execute("SELECT report_json FROM page_spec_checks WHERE id = ?", (check_id,)).fetchone()
        if row is None:
            raise RuntimeNotFound(check_id)
        return _load(row["report_json"])

    @_synchronized
    def page_spec_check_history(self, version_id: str) -> list[dict[str, Any]]:
        self.page_spec_version_by_id(version_id)
        rows = self.connection.execute(
            "SELECT report_json FROM page_spec_checks WHERE version_id = ? ORDER BY seq", (version_id,)
        )
        return [_load(row["report_json"]) for row in rows]

    @_synchronized
    def page_spec_version_by_id(self, version_id: str) -> dict[str, Any]:
        row = self.connection.execute(
            "SELECT project_id FROM natural_page_versions WHERE id = ?", (version_id,)
        ).fetchone()
        if row is None:
            raise RuntimeNotFound(version_id)
        return self.page_spec_version(row["project_id"], version_id)

    @_synchronized
    def ticket_delivery_eligible(self, revision_id: str) -> bool:
        row = self.connection.execute("""
            SELECT c.source_hash, c.field_mapping_json FROM revisions v
            JOIN runs r ON r.id = v.run_id AND r.contract_id = v.contract_id
            JOIN projects p ON p.id = r.project_id
            JOIN contracts c ON c.id = v.contract_id AND c.project_id = p.id
            WHERE v.id = ? AND v.id = r.active_revision_id AND v.id = p.active_revision_id
              AND v.layout = 'split' AND v.mode = 'fixed' AND v.parent_id IS NULL
              AND r.status = 'succeeded' AND r.mode = 'fixed'
        """, (revision_id,)).fetchone()
        if row is None:
            return False
        try:
            document, mapping = ticket_inputs()
        except OSError:
            return False
        return row["source_hash"] == _hash(document) and row["field_mapping_json"] == _json(mapping)

    def check_build(self, revision_id: str, *, ticket: bool = False) -> dict[str, Any]:
        if not self._check_lock.acquire(blocking=False):
            raise RuntimeConflict("已有构建或浏览器检查正在运行")
        try:
            with self._lock:
                revision = self.revision(revision_id)
                run = self.connection.execute("""
                    SELECT r.id FROM runs r JOIN projects p ON p.id = r.project_id
                    WHERE r.active_revision_id = ? AND p.active_revision_id = ?
                      AND r.status = 'succeeded' AND r.mode = 'fixed'
                """, (revision_id, revision_id)).fetchone()
                if not run:
                    raise RuntimeConflict("仅可检查固定响应任务的当前选中版本")
                if ticket != self.ticket_delivery_eligible(revision_id):
                    raise RuntimeConflict("当前版本不可在此构建入口执行")

            # Do not hold the database lock during Docker I/O. A concurrent edit
            # may switch the active revision; the evidence still belongs here.
            if self._build_runner is None:
                evidence = {"result": "blocked", "stage": "disabled", "summary": "隔离运行器未启用，构建未执行"}
            elif ticket:
                evidence = self._build_runner.build_ticket(revision["spec"])
            else:
                evidence = self._build_runner(revision["spec"])
            report = {**evidence, "id": _id("check"), "revisionId": revision_id, "sourceHash": revision["sourceHash"],
                      "suiteVersion": _TICKET_BUILD_SUITE if ticket else "documents-build-v1", "createdAt": _now()}
            with self._lock, self.connection:
                self.connection.execute("INSERT INTO build_checks(id, revision_id, report_json) VALUES (?, ?, ?)",
                                        (report["id"], revision_id, _json(report)))
                self._append_event(run["id"], "check." + report["result"], report["summary"],
                                   {"revisionId": revision_id, "checkId": report["id"]})
            return report
        finally:
            self._check_lock.release()

    @_synchronized
    def build_check(self, check_id: str) -> dict[str, Any]:
        row = self.connection.execute("SELECT report_json FROM build_checks WHERE id = ?", (check_id,)).fetchone()
        if row is None:
            raise RuntimeNotFound(check_id)
        return _load(row["report_json"])

    @_synchronized
    def build_history(self, revision_id: str) -> list[dict[str, Any]]:
        rows = self.connection.execute("SELECT report_json FROM build_checks WHERE revision_id = ? ORDER BY seq",
                                       (revision_id,))
        return [_load(row["report_json"]) for row in rows]

    @_synchronized
    def export_current_revision(self, run_id: str, *, ticket: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
        run = self._run_row(run_id)
        revision_id = run["active_revision_id"]
        project = self._project_row(run["project_id"])
        if (run["status"] != "succeeded" or run["mode"] != "fixed" or not revision_id
                or project["active_revision_id"] != revision_id):
            raise RuntimeConflict("仅可导出固定响应任务当前选中的版本")
        revision = self.revision(revision_id)
        if revision["layout"] != "split":
            raise RuntimeConflict("当前导出仅支持 B 分栏版本")
        if ticket != self.ticket_delivery_eligible(revision_id):
            raise RuntimeConflict("当前版本不可在此导出入口下载")
        build = self._latest_check("build", revision_id)
        if not build or build.get("result") != "passed" or (build.get("suiteVersion") == _TICKET_BUILD_SUITE) != ticket:
            raise RuntimeConflict("当前版本最新构建未通过，不能导出")
        return revision, build

    @property
    def browser_enabled(self) -> bool:
        return self._browser_runner is not None

    def check_browser(self, revision_id: str) -> dict[str, Any]:
        if not self._check_lock.acquire(blocking=False):
            raise RuntimeConflict("已有构建或浏览器检查正在运行")
        try:
            with self._lock:
                revision = self.revision(revision_id)
                current = self.connection.execute("""
                    SELECT r.id FROM runs r JOIN projects p ON p.id = r.project_id
                    WHERE r.active_revision_id = ? AND p.active_revision_id = ?
                      AND r.status = 'succeeded' AND r.mode = 'fixed'
                """, (revision_id, revision_id)).fetchone()
                if not current:
                    raise RuntimeConflict("仅可检查固定响应任务的当前选中版本")
                build = self._latest_check("build", revision_id)
                if build and build.get("suiteVersion") == _TICKET_BUILD_SUITE:
                    raise RuntimeConflict("外部交付版本不支持工作台浏览器运行器")
                if not build or build["result"] != "passed":
                    raise RuntimeConflict("浏览器检查前必须先通过当前版本构建")
            if self._browser_runner is None:
                evidence = {"result": "blocked", "stage": "disabled", "summary": "浏览器运行器未启用，检查未执行"}
            else:
                evidence = self._browser_runner(revision["spec"], build_project_hash=build.get("projectHash"))
            report = {**evidence, "id": _id("browser"), "revisionId": revision_id,
                      "sourceHash": revision["sourceHash"], "buildCheckId": build["id"],
                      "suiteVersion": "documents-browser-v1", "createdAt": _now()}
            with self._lock, self.connection:
                self.connection.execute("INSERT INTO browser_checks(id, revision_id, report_json) VALUES (?, ?, ?)",
                                        (report["id"], revision_id, _json(report)))
                self._append_event(current["id"], "browser." + report["result"], report["summary"],
                                   {"revisionId": revision_id, "checkId": report["id"]})
            return report
        finally:
            self._check_lock.release()

    @_synchronized
    def browser_check(self, check_id: str) -> dict[str, Any]:
        row = self.connection.execute("SELECT report_json FROM browser_checks WHERE id = ?", (check_id,)).fetchone()
        if row is None:
            raise RuntimeNotFound(check_id)
        return _load(row["report_json"])

    @_synchronized
    def browser_history(self, revision_id: str) -> list[dict[str, Any]]:
        rows = self.connection.execute("SELECT report_json FROM browser_checks WHERE revision_id = ? ORDER BY seq",
                                       (revision_id,))
        return [_load(row["report_json"]) for row in rows]

    @_synchronized
    def revise(self, run_id: str, base_id: str, instruction: str | None, restore_parent: bool, *,
               confirmation: str | None = None) -> dict[str, Any]:
        run = self._run_row(run_id)
        if run["status"] != "succeeded" or not base_id or base_id != run["active_revision_id"]:
            raise RuntimeConflict("当前版本已变化，请重新读取任务")
        if self._project_row(run["project_id"])["active_revision_id"] != base_id:
            raise RuntimeConflict("项目已切换到其他任务")
        base = self.revision(base_id)
        if base["layout"] != "split":
            raise RuntimeConflict("当前仅支持修改 B 分栏")
        if not isinstance(restore_parent, bool) or restore_parent == (instruction is not None):
            raise ValueError("请选择局部修改或回退其中一项")
        trace = []
        calls = []
        if restore_parent:
            if not base["parentId"]:
                raise RuntimeConflict("没有可回退的父版本")
            spec = self.revision(base["parentId"])["spec"]
            kind, summary = "revision.restored", "已恢复上一版的失败原因样式"
        else:
            if base["spec"]["detail"].get("emphasizeFailure"):
                raise RuntimeConflict("当前版本已突出失败原因")
            if run["mode"] in ("review", "live"):
                approval_id = self.reviews.for_run(run_id)
                agent = self.reviews.agent(approval_id, ["edit", run_id, base_id], confirmation, run_id,
                                           RuntimeConflict, confirm=self._confirm_live, live_send=self._live_send)
                before = self.live_approval(approval_id)["calls"]
                try:
                    spec, trace = agent.edit(instruction.strip() if isinstance(instruction, str) else instruction, base["spec"])
                except (ValueError, RuntimeError):
                    if self.live_approval(approval_id)["calls"] > before:
                        with self.connection:
                            mode = run["mode"]
                            self._append_event(run_id, f"{mode}.rejected", f"{_MODE_LABEL[mode]}未生成新版本",
                                               {"attempt": before + 1})
                    raise
            else:
                with self._capture_simulation(run["mode"], run_id) as calls:
                    agent = self._simulation_agent if run["mode"] == "simulated" else self.agent
                    spec, trace = agent.edit(instruction, base["spec"])
            kind, summary = "revision.edited", "已突出详情中的失败原因"

        revision_id = _id("revision")
        with self.connection:
            self.connection.execute(
                "INSERT INTO revisions(id, run_id, parent_id, contract_id, layout, spec_json, source_hash, mode, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (revision_id, run_id, base_id, run["contract_id"], base["layout"], _json(spec), _hash(spec), run["mode"], _now()),
            )
            self.connection.execute("UPDATE runs SET active_revision_id = ? WHERE id = ?", (revision_id, run_id))
            self.connection.execute("UPDATE projects SET active_revision_id = ? WHERE id = ?", (revision_id, run["project_id"]))
            self._append_event(run_id, kind, summary, {
                "revisionId": revision_id, "parentId": base_id, "path": "/detail/emphasizeFailure",
                "emphasized": spec["detail"].get("emphasizeFailure", False),
                **({"toolCalls": trace} if trace else {}),
                **({"simulatedCalls": calls} if calls else {}),
            })
        return self.snapshot(run_id)

    @_synchronized
    def snapshot(self, run_id: str) -> dict[str, Any]:
        run = self._run_row(run_id)
        revisions = self.connection.execute(
            "SELECT * FROM revisions WHERE run_id = ? AND parent_id IS NULL ORDER BY layout",
            (run_id,),
        ).fetchall()
        active = self.revision(run["active_revision_id"]) if run["active_revision_id"] else None
        snapshot = {
            "id": run["id"],
            "projectId": run["project_id"],
            "contractId": run["contract_id"],
            "requirement": run["requirement"],
            "requestKey": run["request_key"],
            "status": run["status"],
            "mode": run["mode"],
            "execution": self._execution(run_id, run["mode"], run["active_revision_id"]),
            "pendingDecision": _load(run["pending_decision_json"]),
            "candidates": [self._revision_view(row) for row in revisions],
            "activeRevision": active,
            "lastEventSeq": self._last_event_seq(run_id),
            "createdAt": run["created_at"],
        }
        if active and self.ticket_delivery_eligible(active["id"]):
            snapshot["ticketDelivery"] = {
                "buildEnabled": self.build_enabled, "build": self._latest_check("build", active["id"]),
            }
        return snapshot

    def _latest_check(self, kind: str, revision_id: str) -> dict[str, Any] | None:
        table = {"build": "build_checks", "browser": "browser_checks"}[kind]
        row = self.connection.execute(
            f"SELECT report_json FROM {table} WHERE revision_id = ? ORDER BY seq DESC LIMIT 1", (revision_id,),
        ).fetchone()
        return _load(row["report_json"]) if row else None

    def _execution(self, run_id: str, mode: str, revision_id: str | None) -> dict[str, Any]:
        execution = {"modelCalls": 0, "checks": {"build": "not_run", "browser": "not_run"}}
        if revision_id:
            for kind in ("build", "browser"):
                latest = self._latest_check(kind, revision_id)
                if latest:
                    execution["checks"][kind] = latest["result"]
        if mode in ("review", "live"):
            execution[mode] = self.live_approval(self.reviews.for_run(run_id))
            if mode == "live":
                execution["modelCalls"] = execution[mode]["calls"]
        if mode == "simulated":
            rows = self.connection.execute(
                "SELECT payload_json FROM events WHERE run_id = ? AND kind IN (?, ?, ?)",
                (run_id, "candidates.ready", "revision.edited", "simulation.rejected"),
            )
            calls = [call for row in rows for call in _load(row["payload_json"]).get("simulatedCalls", [])]
            execution["simulation"] = {
                "calls": len(calls),
                "inputTokens": sum(call["inputTokens"] or 0 for call in calls),
                "outputTokens": sum(call["outputTokens"] or 0 for call in calls),
                "unreportedUsage": sum(call["inputTokens"] is None or call["outputTokens"] is None for call in calls),
            }
        return execution

    @_synchronized
    def events(self, run_id: str, after: int = 0) -> list[dict[str, Any]]:
        self._run_row(run_id)
        rows = self.connection.execute(
            "SELECT * FROM events WHERE run_id = ? AND seq > ? ORDER BY seq",
            (run_id, after),
        ).fetchall()
        return [
            {
                "runId": row["run_id"], "seq": row["seq"], "kind": row["kind"],
                "summary": row["summary"], "payload": _load(row["payload_json"]), "createdAt": row["created_at"],
            }
            for row in rows
        ]

    def _append_event(self, run_id: str, kind: str, summary: str, payload: dict[str, Any]) -> None:
        seq = self._last_event_seq(run_id) + 1
        self.connection.execute(
            "INSERT INTO events(run_id, seq, kind, summary, payload_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, seq, kind, summary, _json(payload), _now()),
        )

    def _last_event_seq(self, run_id: str) -> int:
        row = self.connection.execute("SELECT COALESCE(MAX(seq), 0) AS seq FROM events WHERE run_id = ?", (run_id,)).fetchone()
        return int(row["seq"])

    def _revision_view(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"], "parentId": row["parent_id"], "layout": row["layout"], "mode": row["mode"],
            "sourceHash": row["source_hash"], "spec": _load(row["spec_json"]),
        }

    def _project_row(self, project_id: str) -> sqlite3.Row:
        row = self.connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise RuntimeNotFound(project_id)
        return row

    def _contract_row(self, contract_id: str) -> sqlite3.Row:
        row = self.connection.execute("SELECT * FROM contracts WHERE id = ?", (contract_id,)).fetchone()
        if row is None:
            raise RuntimeNotFound(contract_id)
        return row

    def _run_row(self, run_id: str) -> sqlite3.Row:
        row = self.connection.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise RuntimeNotFound(run_id)
        return row
