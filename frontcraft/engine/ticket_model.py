"""Local approval records for simulated ticket proposals; no network transport."""

import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass

from engine.design_agent import BudgetExceeded
from engine.deepseek import request_body, send_once
from engine.live_policy import BUDGET, INPUT_RATE, MAX_CALLS, MODEL, OUTPUT_RATE, RESERVE
from engine.natural_language_spec import OfflineTicketAdapter, ticket_observation
from engine.responses_adapter import build_request


PREVIEW_SECONDS = 300


class TicketModelConflict(ValueError):
    """A simulated request cannot be used at this checkpoint."""


@dataclass(frozen=True)
class OfflineTicketApproval:
    """In-memory rehearsal only. Never a credential or permission to send."""

    request_id: str
    run_id: str
    base_id: str | None
    source_hash: str
    model: str
    request_sha256: str
    expires_at: int
    calls: int = 1

    @classmethod
    def review(cls, preview):
        payload = preview["payload"]
        expires = preview["expiresAt"]
        if (preview["mode"] != "simulated" or payload.get("model") != MODEL
                or type(expires) is not int or expires <= time.time()):
            raise TicketModelConflict("仅可审阅有效的固定模型模拟预览")
        return cls(preview["id"], preview["runId"], preview["baseId"], preview["sourceHash"],
                   MODEL, hashlib.sha256(request_body(payload)).hexdigest(), expires)

    def require_match(self, row):
        expected = OfflineTicketApproval.review({
            "id": row["id"], "runId": row["run_id"], "baseId": row["base_id"],
            "sourceHash": row["source_hash"], "expiresAt": row["expires_at"],
            "mode": "simulated", "payload": json.loads(row["payload_json"]),
        })
        if (row["status"] != "preview" or type(self.calls) is not int
                or type(self.expires_at) is not int or self != expected):
            raise TicketModelConflict("单次离线审批与当前模拟预览不匹配")


def deepseek_ticket_transport(payload):
    """Send one approved ticket payload using the server process credential."""
    if not isinstance(payload, dict) or not isinstance(payload.get("input"), str):
        raise ValueError("请求不符合固定工单请求")
    try:
        request = json.loads(payload["input"])
        if not isinstance(request, dict) or not isinstance(request.get("instruction"), str):
            raise ValueError
        instruction = request.pop("instruction")
        if not instruction.strip() or len(instruction) > 2000 or len(instruction.encode("utf-8")) > 4096:
            raise ValueError
        expected = build_request(MODEL, "ticket_page_spec", instruction, request)
    except (TypeError, ValueError, json.JSONDecodeError):
        raise ValueError("请求不符合固定工单请求") from None
    if payload != expected:
        raise ValueError("请求不符合固定工单请求")
    key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not key.strip():
        raise ValueError("未配置 DEEPSEEK_API_KEY")
    return send_once(key, payload)


def ticket_model_response(payload):
    """Deterministic local fixture, not a measure of model comprehension."""
    observation = json.loads(payload["input"])
    current = observation["currentCopy"]
    display = observation.get("currentDisplay", {})
    call = OfflineTicketAdapter({"page": current, "presentation": display}).next_call("ticket_page_spec", observation["instruction"], observation)
    outcome = call.arguments
    decision = {"ready": "generate", "rejected": "reject", "clarification_required": "clarify"}[outcome["status"]]
    patch = outcome.get("page", {})
    arguments = {"decision": decision, "question": outcome.get("question"), "page": {
        key: patch[key] if key in patch and patch[key] != value else None for key, value in current.items()
    }}
    if display:
        proposed = outcome.get("presentation", {})
        arguments["presentation"] = {
            key: proposed[key] if key in proposed and proposed[key] != value else None
            for key, value in display.items()
        }
    return {"status": "completed", "usage": {"input_tokens": 31, "output_tokens": 7},
            "output": [{"type": "function_call", "name": "decide_ticket_page_spec",
                        "arguments": json.dumps(arguments, ensure_ascii=False)}]}


class TicketModelLedger:
    def __init__(self, connection):
        self.db = connection
        self.db.execute("""CREATE TABLE IF NOT EXISTS ticket_model_requests (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
            base_id TEXT, source_hash TEXT NOT NULL, payload_json TEXT NOT NULL,
            expires_at INTEGER NOT NULL, status TEXT NOT NULL
        )""")
        self.db.execute("CREATE INDEX IF NOT EXISTS ticket_model_by_run ON ticket_model_requests(run_id, status)")
        self.db.execute("""CREATE TABLE IF NOT EXISTS ticket_model_attempts (
            request_id TEXT PRIMARY KEY REFERENCES ticket_model_requests(id),
            charge INTEGER NOT NULL, usage_json TEXT, proposal_json TEXT
        )""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS ticket_model_confirmations (
            request_id TEXT PRIMARY KEY REFERENCES ticket_model_attempts(request_id),
            version_id TEXT NOT NULL REFERENCES natural_page_versions(id)
        )""")

    def preview(self, run_id, base_id, source_hash, requirement, base):
        if (not isinstance(requirement, str) or not requirement.strip() or len(requirement) > 2000
                or len(requirement.encode("utf-8")) > 4096):
            raise ValueError("需求不能为空或超过 2000 个字符、4096 字节")
        payload = build_request(MODEL, "ticket_page_spec", requirement.strip(), ticket_observation(base, requirement))
        request_id = uuid.uuid4().hex
        expires = int(time.time()) + PREVIEW_SECONDS
        with self.db:
            self.db.execute("DELETE FROM ticket_model_requests WHERE run_id = ? AND status = 'preview'", (run_id,))
            self.db.execute("""UPDATE ticket_model_requests SET status = 'dismissed'
                WHERE run_id = ? AND status = 'consumed' AND id IN (
                    SELECT request_id FROM ticket_model_attempts WHERE proposal_json IS NOT NULL
                    EXCEPT SELECT request_id FROM ticket_model_confirmations
                )""", (run_id,))
            self.db.execute("""INSERT INTO ticket_model_requests
                (id, run_id, base_id, source_hash, payload_json, expires_at, status)
                VALUES (?, ?, ?, ?, ?, ?, 'preview')""",
                (request_id, run_id, base_id, source_hash, json.dumps(payload, ensure_ascii=False), expires))
        return {"id": request_id, "runId": run_id, "baseId": base_id, "sourceHash": source_hash,
                "mode": "simulated", "expiresAt": expires, "reservedMicroCny": RESERVE, "payload": payload}

    def dismiss(self, run_id, request_id):
        with self.db:
            deleted = self.db.execute(
                "DELETE FROM ticket_model_requests WHERE id = ? AND run_id = ? AND status = 'preview'",
                (request_id, run_id),
            )
            if deleted.rowcount:
                return {"dismissed": True}
            dismissed = self.db.execute("""UPDATE ticket_model_requests SET status = 'dismissed'
                WHERE id = ? AND run_id = ? AND status = 'consumed'
                AND id IN (SELECT request_id FROM ticket_model_attempts WHERE proposal_json IS NOT NULL)
                AND id NOT IN (SELECT request_id FROM ticket_model_confirmations)""", (request_id, run_id))
            if not dismissed.rowcount:
                raise KeyError(request_id)
        return {"dismissed": True}

    def request(self, run_id, request_id):
        row = self.db.execute("SELECT * FROM ticket_model_requests WHERE id = ? AND run_id = ?",
                              (request_id, run_id)).fetchone()
        if row is None:
            raise KeyError(request_id)
        return row

    def reserve(self, run_id, request_id, source_hash):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.request(run_id, request_id)
            if row["status"] != "preview" or row["expires_at"] <= time.time() or row["source_hash"] != source_hash:
                raise TicketModelConflict("模拟请求已消费、已过期或基准已变化，请重新审阅")
            count, spent, unsettled = self.db.execute(
                """SELECT COUNT(*), COALESCE(SUM(charge), 0), COUNT(*) - COUNT(usage_json)
                FROM ticket_model_attempts JOIN ticket_model_requests ON request_id = id WHERE run_id = ?""",
                (run_id,),
            ).fetchone()
            if unsettled:
                raise BudgetExceeded("存在未结算的模拟用量，已暂停当前任务的模拟请求")
            if count >= MAX_CALLS or spent + RESERVE > BUDGET:
                raise BudgetExceeded("当前任务的模拟额度不足")
            self.db.execute("UPDATE ticket_model_requests SET status = 'consumed' WHERE id = ?", (request_id,))
            self.db.execute("INSERT INTO ticket_model_attempts(request_id, charge) VALUES (?, ?)", (request_id, RESERVE))
        return json.loads(row["payload_json"])

    def settle(self, request_id, usage, proposal=None):
        charge = usage["inputTokens"] * INPUT_RATE + usage["outputTokens"] * OUTPUT_RATE
        with self.db:
            self.db.execute("""UPDATE ticket_model_attempts SET charge = ?, usage_json = ?, proposal_json = ?
                WHERE request_id = ?""", (charge, json.dumps(usage),
                                         None if proposal is None else json.dumps(proposal, ensure_ascii=False), request_id))

    def result(self, run_id, request_id):
        row = self.request(run_id, request_id)
        if row["status"] != "consumed":
            raise TicketModelConflict("没有可确认的模拟提案")
        result = self.db.execute("""SELECT proposal_json, version_id FROM ticket_model_attempts
            LEFT JOIN ticket_model_confirmations USING (request_id) WHERE request_id = ?""", (request_id,)).fetchone()
        if result is None or result["proposal_json"] is None:
            raise TicketModelConflict("没有可确认的模拟提案")
        proposal = json.loads(result["proposal_json"])
        if proposal["status"] != "ready":
            raise TicketModelConflict("澄清或拒绝结果不可保存")
        return row, proposal["spec"], result["version_id"]

    def mark_confirmed(self, request_id, version_id):
        inserted = self.db.execute("""INSERT OR IGNORE INTO ticket_model_confirmations(request_id, version_id)
            SELECT id, ? FROM ticket_model_requests WHERE id = ? AND status = 'consumed'""", (version_id, request_id))
        if not inserted.rowcount:
            raise TicketModelConflict("模拟提案已弃用或已确认，请重新检查版本")
