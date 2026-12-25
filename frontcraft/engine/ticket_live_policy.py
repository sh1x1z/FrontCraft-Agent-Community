"""Independent approval and accounting for real ticket-model requests."""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass

from engine.design_agent import BudgetExceeded


TICKET_LIVE_PROVIDERS = ("deepseek", "bailian")
TICKET_LIVE_FIXED_MODELS = {"deepseek": "deepseek-flash"}
TICKET_LIVE_SCOPE = ("requirement", "current_copy", "current_display", "tool_definitions")
TICKET_LIVE_MAX_CALLS = 2
TICKET_LIVE_MAX_BUDGET = 50_000
TICKET_LIVE_INPUT_LIMIT = 8_192
TICKET_LIVE_OUTPUT_LIMIT = 256
TICKET_LIVE_INPUT_RATE = 2
TICKET_LIVE_OUTPUT_RATE = 8
TICKET_LIVE_RESERVE = (
    TICKET_LIVE_INPUT_LIMIT * TICKET_LIVE_INPUT_RATE
    + TICKET_LIVE_OUTPUT_LIMIT * TICKET_LIVE_OUTPUT_RATE
)
PREVIEW_SECONDS = 300
TICKET_BUDGET_LIMITS = {"smoke": 50_000, "round": 500_000, "full": 2_300_000}

# Beijing standard, uncached, micro-CNY/token. No assumed free quota or batch discount.
QWEN4_MAX_ESTIMATE = TICKET_LIVE_INPUT_LIMIT * 10 + TICKET_LIVE_OUTPUT_LIMIT * 30
# Non-thinking Plus costs 0.8/2 micro-CNY per token. Round the total up once.
QWEN_PLUS_ESTIMATE = (TICKET_LIVE_INPUT_LIMIT * 8 + TICKET_LIVE_OUTPUT_LIMIT * 20 + 9) // 10


def ticket_preflight_estimate(config, estimate):
    if config.provider != "bailian" or config.model not in ("qwen-plus", "qwen4-max"):
        return estimate
    if config.region != "cn-beijing":
        raise ValueError(f"尚未核实该地域的 {config.model} 费率")
    return max(estimate, QWEN_PLUS_ESTIMATE if config.model == "qwen-plus" else QWEN4_MAX_ESTIMATE)


@dataclass(frozen=True)
class TicketBudget:
    """One reviewed ordinal in the shared ledger, not a provider-side price guarantee."""

    stage: str
    ordinal: int
    estimate: int

    @property
    def reserve(self):
        return max(self.estimate, TICKET_LIVE_RESERVE)

    def __post_init__(self):
        if self.stage not in TICKET_BUDGET_LIMITS:
            raise ValueError("未知工单预算阶段")
        if (type(self.ordinal) is not int or self.ordinal < 1
                or self.ordinal * TICKET_LIVE_MAX_BUDGET > TICKET_BUDGET_LIMITS[self.stage]):
            raise ValueError("账本序号超出本阶段累计次数或预算")
        if type(self.estimate) is not int or not 1 <= self.estimate <= TICKET_LIVE_MAX_BUDGET:
            raise ValueError("单次估值必须为 1 至 50000 微元")


class TicketLiveConflict(ValueError):
    """A ticket-live approval or request cannot advance."""


class TicketBudgetBlocked(BudgetExceeded):
    """A local budget check blocked the request before transport."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


class TicketLiveLedger:
    """Persist ticket-live approvals separately from the design-live ledger."""

    def __init__(self, connection: sqlite3.Connection, budget: TicketBudget | None = None):
        self.budget = budget
        self.reserve_amount = budget.reserve if budget else TICKET_LIVE_RESERVE
        self.db = connection
        self.db.execute("""CREATE TABLE IF NOT EXISTS ticket_live_approvals (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
            provider TEXT NOT NULL, model TEXT NOT NULL, scope_json TEXT NOT NULL,
            max_calls INTEGER NOT NULL, budget INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0, spent INTEGER NOT NULL DEFAULT 0,
            preview_hash TEXT, expires_at INTEGER
        )""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS ticket_live_requests (
            id TEXT PRIMARY KEY, approval_id TEXT NOT NULL REFERENCES ticket_live_approvals(id),
            run_id TEXT NOT NULL REFERENCES runs(id), base_id TEXT, source_hash TEXT NOT NULL,
            payload_json TEXT NOT NULL, expires_at INTEGER NOT NULL, status TEXT NOT NULL
        )""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS ticket_live_attempts (
            request_id TEXT PRIMARY KEY REFERENCES ticket_live_requests(id),
            charge INTEGER NOT NULL, usage_json TEXT, proposal_json TEXT
        )""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS ticket_live_versions (
            request_id TEXT PRIMARY KEY REFERENCES ticket_live_requests(id),
            version_id TEXT NOT NULL UNIQUE REFERENCES natural_page_versions(id)
        )""")

    def confirmed_version(self, request_id):
        row = self.db.execute("SELECT version_id FROM ticket_live_versions WHERE request_id = ?",
                              (request_id,)).fetchone()
        return row["version_id"] if row else None

    @staticmethod
    def _validate_scope(scope):
        if not isinstance(scope, list) or tuple(scope) != TICKET_LIVE_SCOPE:
            raise TicketLiveConflict("工单真实调用外发范围必须固定为需求、当前文案、当前展示设置和工具定义")

    def create(self, run_id, provider, model, max_calls, budget, scope):
        if provider not in TICKET_LIVE_PROVIDERS:
            raise TicketLiveConflict("工单真实调用仅支持 deepseek 或 bailian")
        if not isinstance(model, str) or not model.strip():
            raise TicketLiveConflict("工单真实调用必须指定模型")
        if provider in TICKET_LIVE_FIXED_MODELS and model != TICKET_LIVE_FIXED_MODELS[provider]:
            raise TicketLiveConflict("工单真实调用的模型与供应商预设不匹配")
        if type(max_calls) is not int or not 1 <= max_calls <= TICKET_LIVE_MAX_CALLS:
            raise TicketLiveConflict("工单真实调用上限必须为 1 至 2 次")
        if type(budget) is not int or not 1 <= budget <= TICKET_LIVE_MAX_BUDGET:
            raise TicketLiveConflict("工单真实调用预算必须为 1 至 50000 微元")
        self._validate_scope(scope)
        approval_id = secrets.token_hex(16)
        with self.db:
            self.db.execute(
                """INSERT INTO ticket_live_approvals
                (id, run_id, provider, model, scope_json, max_calls, budget)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (approval_id, run_id, provider, model, json.dumps(scope), max_calls, budget),
            )
        return self.snapshot(approval_id)

    def _row(self, approval_id):
        row = self.db.execute("SELECT * FROM ticket_live_approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise KeyError(approval_id)
        return row

    def snapshot(self, approval_id):
        row = self._row(approval_id)
        return {
            "id": row["id"], "runId": row["run_id"], "mode": "ticket-live",
            "provider": row["provider"], "model": row["model"],
            "scope": json.loads(row["scope_json"]), "maxCalls": row["max_calls"],
            "budgetMicroCny": row["budget"], "calls": row["attempts"],
            "spentMicroCny": row["spent"], "requiresTerminalConfirmation": True,
            "status": "active" if row["attempts"] < row["max_calls"] else "exhausted",
        }

    def preview(self, approval_id, run_id, base_id, source_hash, payload):
        row = self._row(approval_id)
        if row["run_id"] != run_id:
            raise TicketLiveConflict("工单真实审批与任务不匹配")
        if row["attempts"] >= row["max_calls"]:
            raise BudgetExceeded("工单真实调用已达到审批上限")
        request_id = uuid.uuid4().hex
        expires = int(time.time()) + PREVIEW_SECONDS
        with self.db:
            self.db.execute(
                """INSERT INTO ticket_live_requests
                (id, approval_id, run_id, base_id, source_hash, payload_json, expires_at, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'preview')""",
                (request_id, approval_id, run_id, base_id, source_hash,
                 json.dumps(payload, ensure_ascii=False), expires),
            )
        return {
            "id": request_id, "runId": run_id, "approvalId": approval_id,
            "baseId": base_id, "sourceHash": source_hash, "mode": "ticket-live",
            "expiresAt": expires, "reservedMicroCny": self.reserve_amount,
            "payload": payload,
        }

    def request(self, approval_id, request_id):
        row = self.db.execute(
            "SELECT * FROM ticket_live_requests WHERE id = ? AND approval_id = ? AND status = 'preview'",
            (request_id, approval_id),
        ).fetchone()
        if row is None:
            raise KeyError(request_id)
        return row

    def result(self, approval_id, request_id):
        row = self.db.execute("""
            SELECT r.*, a.usage_json, a.proposal_json FROM ticket_live_requests r
            JOIN ticket_live_attempts a ON a.request_id = r.id
            WHERE r.approval_id = ? AND r.id = ? AND r.status = 'consumed'
            AND a.usage_json IS NOT NULL AND a.proposal_json IS NOT NULL
        """, (approval_id, request_id)).fetchone()
        if row is None:
            raise KeyError(request_id)
        return row

    def preview_snapshot(self, approval_id, request_id):
        row = self.db.execute(
            "SELECT * FROM ticket_live_requests WHERE id = ? AND approval_id = ?",
            (request_id, approval_id),
        ).fetchone()
        if row is None:
            raise KeyError(request_id)
        status = row["status"]
        if status == "preview" and row["expires_at"] <= time.time():
            status = "expired"
        return {
            "id": row["id"], "runId": row["run_id"], "approvalId": row["approval_id"],
            "baseId": row["base_id"], "sourceHash": row["source_hash"], "mode": "ticket-live",
            "expiresAt": row["expires_at"], "status": status,
        }

    def dismiss(self, approval_id, request_id):
        with self.db:
            updated = self.db.execute(
                "UPDATE ticket_live_requests SET status = 'dismissed' WHERE id = ? AND approval_id = ? AND status = 'preview'",
                (request_id, approval_id),
            )
            if not updated.rowcount:
                raise TicketLiveConflict("工单真实预览不存在或已消费")

    def has_unsettled_request(self):
        return self.db.execute(
            "SELECT 1 FROM ticket_live_attempts WHERE usage_json IS NULL LIMIT 1"
        ).fetchone() is not None

    def require_settled_usage(self):
        if self.has_unsettled_request():
            raise TicketBudgetBlocked("unsettled_usage", "存在未结算的工单真实用量，已暂停后续请求")

    def check_budget(self, approval_id):
        self.require_settled_usage()
        approval = self._row(approval_id)
        if (approval["provider"] == "bailian" and approval["model"] == "qwen4-max"
                and self.reserve_amount < QWEN4_MAX_ESTIMATE):
            raise TicketBudgetBlocked("approval_limit", "工单真实调用预留不足以覆盖 qwen4-max 估值")
        if self.budget is None:
            return
        # Count every provider and approval, including attempts before combo mode.
        count = self.db.execute("SELECT COUNT(*) FROM ticket_live_attempts").fetchone()[0]
        if count + 1 != self.budget.ordinal:
            raise TicketBudgetBlocked("ordinal_mismatch", "工单账本序号不符，请重新核对累计预算和授权")
        if approval["attempts"] or self.reserve_amount > approval["budget"]:
            raise TicketBudgetBlocked("approval_limit", "组合模式仅支持单次独立审批，预算须覆盖估值与本地预留")

    def reserve(self, approval_id, request_id, source_hash):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            approval = self._row(approval_id)
            row = self.request(approval_id, request_id)
            if (row["status"] != "preview" or row["expires_at"] <= time.time()
                    or row["source_hash"] != source_hash):
                raise TicketLiveConflict("工单真实请求已消费、过期或基准已变化，请重新预览")
            # Another approval may have reserved a call while the terminal was waiting.
            self.check_budget(approval_id)
            if approval["attempts"] >= approval["max_calls"] or approval["spent"] + self.reserve_amount > approval["budget"]:
                raise TicketBudgetBlocked("approval_limit", "工单真实调用预算不足")
            self.db.execute("UPDATE ticket_live_requests SET status = 'consumed' WHERE id = ?", (request_id,))
            self.db.execute("INSERT INTO ticket_live_attempts(request_id, charge) VALUES (?, ?)",
                            (request_id, self.reserve_amount))
            self.db.execute("UPDATE ticket_live_approvals SET attempts = attempts + 1 WHERE id = ?", (approval_id,))
        return json.loads(row["payload_json"])

    def settle(self, approval_id, request_id, usage, proposal=None):
        if (not isinstance(usage, dict)
                or any(type(usage.get(key)) is not int or usage[key] < 0
                       for key in ("inputTokens", "outputTokens"))):
            raise TicketLiveConflict("工单真实调用缺少有效用量，结果未知")
        if usage["inputTokens"] > TICKET_LIVE_INPUT_LIMIT or usage["outputTokens"] > TICKET_LIVE_OUTPUT_LIMIT:
            raise TicketLiveConflict("工单真实调用用量超过本地预留，结果未知")
        charge = usage["inputTokens"] * TICKET_LIVE_INPUT_RATE + usage["outputTokens"] * TICKET_LIVE_OUTPUT_RATE
        with self.db:
            updated = self.db.execute(
                """UPDATE ticket_live_attempts SET charge = ?, usage_json = ?, proposal_json = ?
                WHERE request_id = ? AND usage_json IS NULL AND request_id IN (
                    SELECT id FROM ticket_live_requests WHERE approval_id = ?
                )""",
                (charge, json.dumps(usage),
                 None if proposal is None else json.dumps(proposal, ensure_ascii=False), request_id, approval_id),
            )
            if not updated.rowcount:
                raise TicketLiveConflict("工单真实请求不存在或已结算")
            self.db.execute("UPDATE ticket_live_approvals SET spent = spent + ? WHERE id = ?", (charge, approval_id))
