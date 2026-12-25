"""Per-request preview, confirmation and durable call accounting."""

import hashlib
import json
import secrets
import sqlite3
import time
from dataclasses import dataclass

from engine.deepseek import request_body
from engine.design_agent import BudgetExceeded, DesignAgent
from engine.responses_adapter import ResponsesAdapter, build_request

MODEL = "deepseek-flash"
SCOPE = ("requirement", "operation_names", "tool_definitions")
MAX_CALLS = 5
LIVE_INSTRUCTIONS = {
    "design": "我需要逐条核对文档详情，切换文档时希望列表一直可见。",
    "edit": "请把文档解析失败的原因标得更醒目，保留当前筛选和选中项。",
}
# Pin the whole synthetic payload, not just its user-visible instruction.
LIVE_HASHES = {
    "design": "a7f9a8e1bbe4849d94590adbd755c01816ed3576f89616667302c14cf3f2dae5",
    "edit": "9ccd7c6da65b5fe63106a49ddfda91d074ab5a1d145d4cd84e97dc79d173538c",
}
BUDGET = 50000
# Frozen T14 rehearsal tariff, in millionths of a yuan. Not a provider-side cap.
INPUT_RATE, OUTPUT_RATE = 2, 8
INPUT_LIMIT, OUTPUT_LIMIT = 8192, 256
RESERVE = INPUT_LIMIT * INPUT_RATE + OUTPUT_LIMIT * OUTPUT_RATE


class UsageUnknown(RuntimeError):
    """The request was reserved but no trustworthy usage report was received."""


@dataclass
class LiveApproval:
    max_calls: int
    budget: int
    scope = SCOPE
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    unknown: int = 0
    pending: bool = False
    overrun: bool = False

    @classmethod
    def create(cls, model, max_calls, budget, scope):
        if model != MODEL:
            raise ValueError("模型不在许可名单中")
        if not isinstance(scope, list) or len(scope) != len(SCOPE) or not all(key in scope for key in SCOPE):
            raise ValueError("外发范围必须限定为需求、操作摘要和工具定义")
        if type(max_calls) is not int or not 1 <= max_calls <= MAX_CALLS:
            raise ValueError("调用上限必须为 1 至 5 次")
        if type(budget) is not int or not 1 <= budget <= BUDGET:
            raise ValueError("预算必须为 1 至 50000 微元")
        return cls(max_calls, budget)

    @property
    def spent(self):
        return self.input_tokens * INPUT_RATE + self.output_tokens * OUTPUT_RATE

    def check_available(self):
        if self.pending or self.unknown or self.overrun:
            raise BudgetExceeded("存在待核对的用量，暂停发送")
        if self.calls >= self.max_calls:
            raise BudgetExceeded("已达到单任务调用上限")
        if self.spent + RESERVE > self.budget:
            raise BudgetExceeded("剩余预算不足以预留本次请求")

    def reserve(self):
        self.check_available()
        self.calls += 1
        self.pending = True

    def record(self, inputs, outputs):
        if not self.pending or any(type(n) is not int or n < 0 for n in (inputs, outputs)):
            raise ValueError("缺少预留或报告用量无效")
        self.input_tokens += inputs
        self.output_tokens += outputs
        self.pending = False
        self.overrun = inputs > INPUT_LIMIT or outputs > OUTPUT_LIMIT

    def record_unknown(self):
        if not self.pending:
            raise ValueError("没有尚未结算的预留")
        self.unknown += 1
        self.pending = False

    def snapshot(self):
        return {"model": MODEL, "maxCalls": self.max_calls, "budgetMicroCny": self.budget,
                "calls": self.calls, "inputTokens": self.input_tokens, "outputTokens": self.output_tokens,
                "spentMicroCny": self.spent, "unreportedUsage": self.unknown + int(self.pending)}


def review_response(payload: dict) -> dict:
    """Local fixture for the opt-in review path, never a real model response."""
    instruction = json.loads(payload["input"])["instruction"]
    tool = payload["tools"][0]["name"]
    args = {}
    if tool == "recommend_layout":
        args = {"choice": "B"}
    elif instruction not in ("突出失败原因", "让失败原因更醒目"):
        tool = "unsupported"
    return {"status": "completed", "usage": {"input_tokens": 31, "output_tokens": 7},
            "output": [{"type": "function_call", "name": tool, "arguments": json.dumps(args)}]}


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class ReviewLedger:
    """One policy per run. A preview grants no authority to make network requests."""

    def __init__(self, connection: sqlite3.Connection):
        self.db = connection
        self.db.execute("""CREATE TABLE IF NOT EXISTS model_approvals (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            model TEXT NOT NULL, scope_json TEXT NOT NULL,
            max_calls INTEGER NOT NULL, budget INTEGER NOT NULL, run_id TEXT UNIQUE,
            attempts TEXT NOT NULL DEFAULT '[]', preview_hash TEXT, expires INTEGER
        )""")

        if "mode" not in {row[1] for row in self.db.execute("PRAGMA table_info(model_approvals)")}:
            self.db.execute("ALTER TABLE model_approvals ADD COLUMN mode TEXT NOT NULL DEFAULT 'review'")
        # Only one live approval can ever reserve a call in this acceptance database.
        self.db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_live_acceptance
            ON model_approvals(mode) WHERE mode='live' AND attempts!='[]'""")

    def live_owner(self):
        row = self.db.execute("SELECT id FROM model_approvals WHERE mode='live' AND attempts!='[]'").fetchone()
        return row[0] if row else None

    def create(self, project_id, model, max_calls, budget, scope, mode):
        policy = LiveApproval.create(model, max_calls, budget, scope)
        if mode not in ("review", "live"):
            raise ValueError("无效的审批模式")
        if mode == "live":
            if max_calls != 2 or budget != BUDGET:
                raise ValueError("本轮验收仅允许两次调用，总预算 ¥0.05")
            if self.live_owner():
                raise BudgetExceeded("本轮验收已绑定任务，不能再次设计")
        approval_id = secrets.token_hex(16)
        with self.db:
            self.db.execute("""INSERT INTO model_approvals(id,project_id,model,scope_json,max_calls,budget,mode)
                VALUES (?,?,?,?,?,?,?)""", (approval_id, project_id, model, json.dumps(scope), policy.max_calls, policy.budget, mode))
        return self.snapshot(approval_id)

    def for_run(self, run_id):
        row = self.db.execute("SELECT id FROM model_approvals WHERE run_id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError("缺少任务审批记录")
        return row["id"]

    def _load(self, approval_id):
        row = self.db.execute("SELECT * FROM model_approvals WHERE id=?", (approval_id,)).fetchone()
        if not row:
            raise ValueError("审批不存在")
        policy = LiveApproval.create(row["model"], row["max_calls"], row["budget"], json.loads(row["scope_json"]))
        attempts = json.loads(row["attempts"])
        for attempt in attempts:
            policy.reserve()
            if attempt.get("inputTokens") is None:
                policy.record_unknown()
            else:
                policy.record(attempt["inputTokens"], attempt["outputTokens"])
        return row, policy, attempts

    def snapshot(self, approval_id):
        row, policy, attempts = self._load(approval_id)
        try:
            policy.check_available()
            status = "active" if row["run_id"] else "ready"
        except BudgetExceeded:
            status = "blocked" if policy.unknown or policy.overrun else "exhausted"
        return {"id": approval_id, "mode": row["mode"], "projectId": row["project_id"], "runId": row["run_id"],
                "status": status, "scope": list(SCOPE), "attempts": attempts, **policy.snapshot()}

    def _check_live(self, row, policy, stage, payload):
        policy.check_available()
        if self.live_owner() not in (None, row["id"]):
            raise BudgetExceeded("本轮验收已绑定其他任务")
        expected = "edit" if policy.calls else "design"
        if stage != expected or hashlib.sha256(request_body(payload)).hexdigest() != LIVE_HASHES[expected]:
            raise ValueError("真实验收仅允许本轮固定合成请求，内容或顺序不符")

    def preview(self, approval_id, instruction, binding):
        row, policy, _ = self._load(approval_id)
        policy.check_available()
        if not isinstance(instruction, str) or len(instruction.encode()) > 4096:
            raise ValueError("需求不能超过 4096 字节")
        if binding[0] == "design":
            observation = {"operations": ["listDocuments", "getDocument"]}
        else:
            observation = {"layout": "split"}
        payload = build_request(MODEL, binding[0], instruction.strip(), observation)
        if row["mode"] == "live":
            self._check_live(row, policy, binding[0], payload)
        ticket = secrets.token_hex(24)
        with self.db:
            self.db.execute("UPDATE model_approvals SET preview_hash=?,expires=? WHERE id=?",
                            (_digest(ticket) + _digest([binding, payload]), int(time.time()) + 300, approval_id))
        return {"payload": payload, "confirmation": ticket, "reservedMicroCny": RESERVE,
                "approval": self.snapshot(approval_id)}

    def dismiss(self, approval_id, ticket):
        with self.db:
            self.db.execute("""UPDATE model_approvals SET preview_hash=NULL,expires=NULL
                WHERE id=? AND substr(preview_hash,1,64)=?""", (approval_id, _digest(ticket)))

    def agent(self, approval_id, binding, ticket, run_id, conflict, *, confirm=None, live_send=None):
        def send(payload):
            row, policy, attempts = self._load(approval_id)
            if not ticket or row["preview_hash"] != _digest(ticket) + _digest([binding, payload]):
                raise conflict("请重新预览并确认本次请求")
            live = row["mode"] == "live"
            if live:
                if not confirm or not live_send or row["expires"] <= time.time():
                    raise conflict("真实发送未开启或预览已过期")
                self._check_live(row, policy, binding[0], payload)
                if not confirm(payload, binding, row, policy):
                    self.dismiss(approval_id, ticket)
                    raise conflict("终端未确认，未发送请求")
            policy.reserve()
            request_hash = hashlib.sha256(request_body(payload)).hexdigest() if live else _digest(payload)
            attempt = {"stage": binding[0], "status": "pending", "requestSha256": request_hash,
                       "createdAt": int(time.time()), "reservedMicroCny": RESERVE}
            attempts.append(attempt)
            # Commit the reservation before dispatch. A crash leaves unknown usage, never a free retry.
            with self.db:
                if live:
                    # Recheck the global slot under a write lock after the terminal wait.
                    self.db.execute("BEGIN IMMEDIATE")
                    if self.live_owner() not in (None, approval_id):
                        raise BudgetExceeded("本轮验收已绑定其他任务")
                    if binding[0] == "edit":
                        active = self.db.execute("""SELECT 1 FROM runs r JOIN projects p ON r.project_id=p.id
                            WHERE r.id=? AND r.active_revision_id=? AND p.active_revision_id=r.active_revision_id""",
                            (run_id, binding[2])).fetchone()
                        if not active:
                            raise conflict("当前版本已变化，请重新预览")
                    elif self.db.execute("SELECT 1 FROM runs WHERE project_id=? AND request_key=?",
                                         (row["project_id"], binding[2])).fetchone():
                        raise conflict("请求键已被使用，请重新预览")
                updated = self.db.execute("""UPDATE model_approvals SET preview_hash=NULL,run_id=?,attempts=?
                    WHERE id=? AND preview_hash=? AND expires>? AND attempts=? AND (run_id IS NULL OR run_id=?)
                    AND mode=? AND max_calls=? AND budget=? AND project_id=?""",
                    (run_id, json.dumps(attempts), approval_id, row["preview_hash"], int(time.time()), row["attempts"],
                     run_id, row["mode"], policy.max_calls, policy.budget, row["project_id"]))
                if updated.rowcount != 1:
                    raise conflict("确认已过期或已使用")
            try:
                reply = live_send(payload) if live else review_response(payload)
                usage = reply.get("usage") if isinstance(reply, dict) else None
                if not isinstance(usage, dict):
                    raise ValueError("缺少用量")
                policy.record(usage.get("input_tokens"), usage.get("output_tokens"))
            except (ValueError, OSError, RuntimeError):
                attempt["status"] = "unknown"
                raise UsageUnknown("用量未知，已停止请求，不自动重试") from None
            else:
                attempt.update(status="reported", inputTokens=usage["input_tokens"], outputTokens=usage["output_tokens"])
            finally:
                with self.db:
                    self.db.execute("UPDATE model_approvals SET attempts=? WHERE id=?", (json.dumps(attempts), approval_id))
            if policy.overrun:
                raise BudgetExceeded("用量超出预留，已停止请求")
            return reply

        return DesignAgent(ResponsesAdapter(MODEL, send))
