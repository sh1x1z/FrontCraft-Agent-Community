"""Deterministic, presentation-only risk labels for ticket proposal diffs."""

from typing import Any


_COPY_FIELDS = frozenset({"title", "description", "reasonLabel"})
_DISPLAY_FIELDS = frozenset({"listDensity", "reasonEmphasis"})


def summarize_ticket_changes(changes: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not changes:
        return None
    if not isinstance(changes, list) or any(
        not isinstance(change, dict)
        or set(change) != {"field", "label", "before", "after"}
        or not all(isinstance(change[key], str) for key in ("field", "label", "before", "after"))
        for change in changes
    ):
        raise ValueError("差异必须是字段级文案或展示设置变更")
    fields = {change["field"] for change in changes}
    if fields <= _COPY_FIELDS:
        return {
            "risk": "low",
            "labels": ["copy-only"],
            "summary": "仅修改受限页面文案，不改变接口、布局或操作。",
            "changeCount": len(changes),
        }
    if fields <= _DISPLAY_FIELDS:
        return {
            "risk": "low",
            "labels": ["presentation-only"],
            "summary": "仅修改受限展示设置，不改变接口、布局或操作。",
            "changeCount": len(changes),
        }
    if fields <= _COPY_FIELDS | _DISPLAY_FIELDS:
        return {
            "risk": "medium",
            "labels": ["copy-only", "presentation-only", "mixed"],
            "summary": "同时修改文案和展示设置，需逐项确认后保存。",
            "changeCount": len(changes),
        }
    return {
        "risk": "high",
        "labels": ["unknown-field"],
        "summary": "发现不在受限白名单内的字段，必须拒绝保存。",
        "changeCount": len(changes),
    }
