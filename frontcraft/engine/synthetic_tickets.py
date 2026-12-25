"""Read-only, loopback synthetic ticket API payloads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "tickets" / "tickets.json"
_TICKETS = json.loads(_FIXTURE.read_text(encoding="utf-8-sig"))
_QUERY_KEYS = {"subject", "state", "pageIndex", "pageSize"}
_STATES = {ticket["state"] for ticket in _TICKETS}


def _query_values(query: dict[str, list[str]]) -> dict[str, str]:
    if (not isinstance(query, dict) or set(query) - _QUERY_KEYS
            or any(not isinstance(values, list) or len(values) != 1 for values in query.values())):
        raise ValueError("工单查询参数无效")
    return {key: values[0] for key, values in query.items()}


def list_tickets(query: dict[str, list[str]]) -> dict[str, Any]:
    values = _query_values(query)
    state = values.get("state", "")
    if state and state not in _STATES:
        raise ValueError("工单状态无效")
    page_raw = values.get("pageIndex", "1")
    size_raw = values.get("pageSize", "10")
    if not page_raw.isascii() or not page_raw.isdecimal() or not size_raw.isascii() or not size_raw.isdecimal():
        raise ValueError("分页参数无效")
    page, size = int(page_raw), int(size_raw)
    if page < 1 or size < 1 or size > 100:
        raise ValueError("分页参数超出范围")
    subject = values.get("subject", "").casefold()
    matched = [ticket for ticket in _TICKETS
               if subject in ticket["subject"].casefold() and (not state or ticket["state"] == state)]
    start = (page - 1) * size
    return {"data": {"records": matched[start:start + size]}, "totalCount": len(matched),
            "pageIndex": page, "pageSize": size}


def get_ticket(ticket_id: str) -> dict[str, Any] | None:
    if not isinstance(ticket_id, str) or not ticket_id or "/" in ticket_id or "\\" in ticket_id:
        return None
    return next((ticket for ticket in _TICKETS if ticket["ticketKey"] == ticket_id), None)
