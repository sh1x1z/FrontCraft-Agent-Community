"""The bounded replacement protocol for fixed B ticket presentation."""

import unicodedata

TICKET_COPY_LABELS = {"title": "标题", "description": "页面说明", "reasonLabel": "处理记录标签"}
TICKET_DISPLAY_LABELS = {"listDensity": "列表密度", "reasonEmphasis": "处理记录"}
TICKET_DISPLAY_VALUES = {
    "listDensity": {"standard": "标准", "compact": "紧凑"},
    "reasonEmphasis": {"normal": "普通", "prominent": "突出"},
}
TICKET_DISPLAY_DEFAULTS = {"listDensity": "standard", "reasonEmphasis": "normal"}
_FIELDS_BY_PATH = {
    **{f"/page/{field}": field for field in TICKET_COPY_LABELS},
    **{f"/presentation/{field}": field for field in TICKET_DISPLAY_LABELS},
}


def validate_ticket_display(field: str, value: object) -> str:
    if not isinstance(value, str) or value not in TICKET_DISPLAY_VALUES[field]:
        raise ValueError("不支持的工单展示设置")
    return value


def validate_ticket_copy(value: object) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > 80
            or any(unicodedata.category(character) in {"Cc", "Cs"} for character in value)):
        raise ValueError("页面展示文案无效")
    return value.strip()


def normalize_ticket_patch(patch: object) -> dict[str, str]:
    """Accept literal replacements only, not general JSON Patch operations."""
    if not isinstance(patch, list) or not 1 <= len(patch) <= len(_FIELDS_BY_PATH):
        raise ValueError("展示修改须包含一至五项替换")
    replacements: dict[str, str] = {}
    for change in patch:
        if not isinstance(change, dict) or set(change) != {"path", "value"}:
            raise ValueError("展示修改仅接受 path 与 value")
        path = change["path"]
        field = _FIELDS_BY_PATH.get(path) if isinstance(path, str) else None
        if field is None or field in replacements:
            raise ValueError("展示修改包含未知或重复路径")
        value = change["value"]
        replacements[field] = (validate_ticket_copy(value) if field in TICKET_COPY_LABELS
                               else validate_ticket_display(field, value))
    return {field: replacements[field] for field in _FIELDS_BY_PATH.values() if field in replacements}
