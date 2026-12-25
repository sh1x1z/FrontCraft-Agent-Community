"""Build a trusted synthetic ticket PageSpec from bounded presentation proposals."""

from __future__ import annotations

import re
import hashlib
import json
import time
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from engine.contracts import parse_openapi_contract
from engine.design_agent import ModelAdapter, ToolCall
from engine.page_spec import build_page_spec
from engine.ticket_presentation import (
    TICKET_COPY_LABELS, TICKET_DISPLAY_DEFAULTS, TICKET_DISPLAY_LABELS, TICKET_DISPLAY_VALUES,
    normalize_ticket_patch, validate_ticket_copy,
    validate_ticket_display,
)
from engine.trusted_ticket import ticket_inputs

_ALLOWED_PAGE_FIELDS = frozenset(TICKET_COPY_LABELS)
TICKET_OBSERVATION = {
    "operations": ("listTickets", "getTicket"), "layout": "split",
    "fields": ("ticketKey", "subject", "state", "changedAt", "resolution"),
}
_COPY_FIELDS = {"标题": "title", "页面说明": "description", "说明": "description", "处理记录标签": "reasonLabel"}
_COPY_FIELD = "|".join(_COPY_FIELDS)
_QUOTED_COPY = r'(?:「([^「」]+)」|“([^“”]+)”|"([^"]+)")'
_COPY_CLAUSE = re.compile(
    r"(?:请)?(?:把|将)?(标题|页面说明|说明|处理记录标签)\s*(?:改成|改为|设为|设置为|换成)\s*" + _QUOTED_COPY
)
_COLLOQUIAL_COPY = re.compile(r"(?:工单页的)?(标题)\s*就叫\s*" + _QUOTED_COPY + r"(?:吧)?")
_QUOTED_COLON_COPY = re.compile(rf"({_COPY_FIELD}) *写成 *[:：] *" + _QUOTED_COPY)
# Without quotes there is no reliable boundary between literal copy and another instruction.
# Accept only a complete read-only description phrase; all other values need quotes.
_PLAIN_DESCRIPTION = re.compile(
    r"(页面说明|说明) *写成 *[:：] *((?:优先|及时|仅|按需)(?:跟进|查看|核对|复核)"
    r"(?:临期|逾期|待办|当日)?(?:事项|工单|记录|告警))"
)
_SINGLE_COPY_KEEP_REST = re.compile(
    rf"(?:请)?(?:把|将)?({_COPY_FIELD})\s*(?:再)?(?:改成|改为|设为|设置为|换成)\s*"
    + _QUOTED_COPY + r"[，,]\s*其余保持不动"
)
_MISSING_VALUE = re.compile(
    rf"(?:希望|想让)(?:{_COPY_FIELD})更(?:有氛围|简洁|清楚|醒目)[，,]\s*(?:暂时)?没想好(?:写什么|怎么写)"
)
_UNDECIDED_FIELD = re.compile(
    rf"({_COPY_FIELD})(?:和|或)({_COPY_FIELD})[，,]\s*有一个要改成\s*" + _QUOTED_COPY + r"[，,]\s*还没定"
)
_CLARIFIED_COPY_REFERENCE = re.compile(
    r"^(?:那一项|(?:标题|说明|标签|处理记录标签)那一项)\s*(?:用|改成|改为|设为|设置为|换成)\s*"
    + _QUOTED_COPY
)
_LOCAL_CLARIFICATION_SECONDS = 300


_DISPLAY_CLAUSES = (
    (re.compile(r"(?:请)?(?:把|将)?列表(?:密度)?\s*(?:改为|改成|设为|恢复)\s*(标准|紧凑)"),
     "listDensity", {"标准": "standard", "紧凑": "compact"}),
    (re.compile(r"(?:请)?(?:把|将)?处理记录\s*(?:改为|改成|设为|恢复)\s*(普通|突出)"),
     "reasonEmphasis", {"普通": "normal", "突出": "prominent"}),
)


def _display_intent(clause: str) -> tuple[str, str] | None:
    if clause in {"突出处理记录", "请突出处理记录"}:
        return "reasonEmphasis", "prominent"
    for pattern, field, values in _DISPLAY_CLAUSES:
        match = pattern.fullmatch(clause)
        if match:
            return field, values[match[1]]
    return None


_DISPLAY_AMBIGUITY = re.compile(r"(?:请)?(?:调整|修改|改一下)(?:列表密度|处理记录样式)")
_LOCAL_DISPLAY_PHRASES = (
    (re.compile(r"请?(?:把|让)?列表(?:弄|再)?紧凑(?:一点|一些|点)"), "列表改为紧凑"),
    (re.compile(r"请?(?:把|让)?处理记录(?:弄|再)?醒目(?:一点|一些|点)"), "处理记录改为突出"),
    (re.compile(r"请?把?列表恢复正常"), "列表改为标准"),
    (re.compile(r"处理记录不用突出"), "处理记录改为普通"),
)


def _local_display_clause(clause: str) -> str:
    # Only rewrite whole local clauses, never quoted copy or the outbound observation.
    for pattern, canonical in _LOCAL_DISPLAY_PHRASES:
        if pattern.fullmatch(clause):
            return canonical
    return clause


_DISPLAY_SPLIT = re.compile(r'「[^「」]*」|“[^“”]*”|"[^"]*"|([，,；;\n])')


def _display_clauses(requirement: str) -> list[str]:
    clauses = []
    start = 0
    for match in _DISPLAY_SPLIT.finditer(requirement):
        if match[1]:
            clauses.append(requirement[start:match.start()].strip())
            start = match.end()
    return [*clauses, requirement[start:].strip()]


def _uses_display(clauses: list[str]) -> bool:
    return any(_display_intent(clause) or _DISPLAY_AMBIGUITY.fullmatch(clause) for clause in clauses)


_STRUCTURAL_TARGET = r"(?:筛选|过滤|按钮|操作|字段|列(?!表)|接口|数据源|布局|分栏|表格|卡片|抽屉|分页|排序|搜索框|工具栏|菜单)"
_STRUCTURAL_ACTION = re.compile(
    rf"(?:新增|添加|增加|加上?|插入|移除|删除|去掉|替换|切换|换用|改用|启用|禁用|隐藏|显示|改成|改为|换成|调整|修改)"
    rf"[^，,；;。\n]*?{_STRUCTURAL_TARGET}"
    rf"|{_STRUCTURAL_TARGET}[^，,；;。\n]*?(?:换成|换为|改为|改成|改用|切换|移除|删除|去掉|隐藏)"
    r"|批量(?:关闭|删除|处理|导出)"
)


def ticket_scope_violation(requirement: str) -> bool:
    """Recognize explicit structural operations, not arbitrary unfamiliar phrasing."""
    # Quoted copy can itself contain punctuation and words like “新增按钮”.
    instruction = re.sub(_QUOTED_COPY, "「」", requirement)
    for clause in re.split(r"[，,；;。\n]|(?:同时|顺便|并且|并|还要|再帮我|但(?:是)?)", instruction):
        clause = clause.strip()
        if re.match(r"^(?:请)?(?:不要|不用|无需|别|不必|不再|不需要|禁止)", clause):
            continue
        if _STRUCTURAL_ACTION.search(clause):
            return True
    return False


def _ticket_base_digest(base: dict[str, Any]) -> str:
    canonical = json.dumps(base, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class LocalClarificationContext:
    """Bounded in-memory continuation state; never part of a model request."""

    field: str | None = None
    base_sha256: str | None = None
    expires_at: float = 0.0

    def remember(self, field: str, base: dict[str, Any], *, now: float | None = None) -> None:
        if field not in _ALLOWED_PAGE_FIELDS:
            self.clear()
            return
        current = time.time() if now is None else now
        self.field = field
        self.base_sha256 = _ticket_base_digest(base)
        self.expires_at = current + _LOCAL_CLARIFICATION_SECONDS

    def resolve(self, base: dict[str, Any], *, now: float | None = None) -> str | None:
        current = time.time() if now is None else now
        if (self.field is None or self.base_sha256 != _ticket_base_digest(base)
                or self.expires_at <= current):
            self.clear()
            return None
        return self.field

    def clear(self) -> None:
        self.field = None
        self.base_sha256 = None
        self.expires_at = 0.0



class OfflineTicketAdapter:
    """Parse complete bounded copy and display clauses without guessing."""

    def __init__(self, base: dict[str, Any], clarification: LocalClarificationContext | None = None):
        self.base = base
        self.clarification = clarification

    def next_call(self, stage: str, instruction: str, observation: dict[str, Any]) -> ToolCall:
        if stage != "ticket_page_spec":
            raise ValueError("仅支持工单展示文案提案")
        changes = {}
        conflicts = []
        needs_clarification = False
        clarify = ToolCall("ticket_spec_decision", {
            "status": "clarification_required", "question": "请为每项指定一次新文案，例如：把标题改为「值班工单」。",
        })
        requirement = instruction.removesuffix("。")
        pending_field = self.clarification.resolve(self.base) if self.clarification else None
        reference = _CLARIFIED_COPY_REFERENCE.fullmatch(requirement)
        if pending_field and reference:
            value = next(text for text in reference.groups() if text is not None)
            try:
                value = validate_ticket_copy(value)
            except ValueError:
                return clarify
            self.clarification.clear()
            return ToolCall("ticket_spec_decision", {"status": "ready", "page": {pending_field: value}})
        if self.clarification:
            self.clarification.clear()
        if _MISSING_VALUE.fullmatch(requirement):
            return ToolCall("ticket_spec_decision", {
                "status": "clarification_required", "question": "确定新文案后，请带字段名重新提交。",
            })
        undecided = _UNDECIDED_FIELD.fullmatch(requirement)
        if undecided and _COPY_FIELDS[undecided[1]] != _COPY_FIELDS[undecided[2]]:
            return ToolCall("ticket_spec_decision", {
                "status": "clarification_required", "question": "请选择一个字段，并在新需求里写明字段名和新文案。",
            })
        display_clauses = [_local_display_clause(clause) for clause in _display_clauses(requirement)]
        uses_display = _uses_display(display_clauses)
        if uses_display:
            clarify = ToolCall("ticket_spec_decision", {
                "status": "clarification_required",
                "question": "请为每项指定一次设置，例如：列表改为紧凑；处理记录改为普通。",
            })
        clauses = display_clauses if uses_display else re.split(r"[；;\n]", requirement)
        for clause in clauses:
            clause = clause.strip()
            if _DISPLAY_AMBIGUITY.fullmatch(clause):
                needs_clarification = True
                continue
            display = _display_intent(clause)
            if display:
                field, value = display
                if field in changes:
                    conflicts.append(TICKET_DISPLAY_LABELS[field])
                    needs_clarification = True
                else:
                    changes[field] = value
                continue
            match = _COPY_CLAUSE.fullmatch(clause) or _COLLOQUIAL_COPY.fullmatch(clause)
            if not match and len(clauses) == 1:
                match = (_SINGLE_COPY_KEEP_REST.fullmatch(clause)
                         or _QUOTED_COLON_COPY.fullmatch(clause)
                         or _PLAIN_DESCRIPTION.fullmatch(clause))
            if not match:
                missing_field = re.fullmatch(
                    r"(?:请)?(?:改一下|修改|把|将)?(标题|页面说明|说明|处理记录标签)(?:改为|改成|设为)?",
                    clause,
                )
                if missing_field:
                    if self.clarification:
                        self.clarification.remember(_COPY_FIELDS[missing_field[1]], self.base)
                    needs_clarification = True
                    continue
                if re.fullmatch(r"(?:请)?(?:改一下|修改|把|将)?(?:标题|页面说明|说明|处理记录标签)?(?:改为|改成|设为)?", clause):
                    needs_clarification = True
                    continue
                return ToolCall("ticket_spec_decision", {"status": "rejected"})
            key = _COPY_FIELDS[match[1]]
            value = next(text for text in match.groups()[1:] if text is not None)
            if key in changes:
                conflicts.append(TICKET_COPY_LABELS[key])
                needs_clarification = True
                continue
            try:
                changes[key] = validate_ticket_copy(value)
            except ValueError:
                needs_clarification = True
        if conflicts:
            fields = "、".join(dict.fromkeys(conflicts))
            return ToolCall("ticket_spec_decision", {
                "status": "clarification_required",
                "question": f"请为每项指定一次值。重复或冲突的字段：{fields}。",
            })
        current = {**self.base["page"], **TICKET_DISPLAY_DEFAULTS, **self.base.get("presentation", {})}
        if needs_clarification or all(current[key] == value for key, value in changes.items()):
            return clarify
        page = {field: value for field, value in changes.items() if field in TICKET_COPY_LABELS}
        display = {field: value for field, value in changes.items() if field in TICKET_DISPLAY_DEFAULTS}
        return ToolCall("ticket_spec_decision", {"status": "ready", "page": page,
                                                **({"presentation": display} if display else {})})


def build_ticket_page_spec(
    contract: dict[str, Any], mapping: dict[str, Any], patch: dict[str, Any]
) -> dict[str, Any]:
    """Apply a presentation-only patch to the repository's trusted ticket mapping."""
    expected_document, expected_mapping = ticket_inputs()
    if contract != parse_openapi_contract(expected_document) or mapping != expected_mapping:
        raise ValueError("自然语言提案仅支持仓库内固定合成工单契约与映射")
    base_spec = build_page_spec(contract, mapping, layout="split")
    if not isinstance(patch, dict) or not patch or set(patch) - _ALLOWED_PAGE_FIELDS:
        raise ValueError("页面展示提案包含未知字段或为空")

    page_patch = {}
    for key, value in patch.items():
        if (not isinstance(value, str) or not value.strip() or len(value) > 80
                or any(ord(character) < 32 for character in value)):
            raise ValueError("页面展示文案无效")
        page_patch[key] = value.strip()

    spec = base_spec
    spec["page"].update(page_patch)
    return spec


@dataclass(frozen=True)
class PageSpecProposal:
    status: str
    spec: dict[str, Any] | None
    question: str | None


def validate_ticket_page_spec(spec: dict[str, Any]) -> bool:
    """Validate a stored candidate against the exact ticket base and bounded page patch."""
    document, mapping = ticket_inputs()
    contract = parse_openapi_contract(document)
    base = build_page_spec(contract, mapping, layout="split")
    if not isinstance(spec, dict) or set(spec) - {"presentation"} != set(base):
        return False
    if "presentation" in spec:
        display = spec["presentation"]
        if not isinstance(display, dict) or not display or display.keys() - TICKET_DISPLAY_DEFAULTS.keys():
            return False
        try:
            if any(validate_ticket_display(field, value) == TICKET_DISPLAY_DEFAULTS[field]
                   for field, value in display.items()):
                return False
        except ValueError:
            return False
    if not isinstance(spec.get("page"), dict) or set(spec["page"]) != set(base["page"]):
        return False
    patch = {key: spec["page"][key] for key in _ALLOWED_PAGE_FIELDS if spec["page"][key] != base["page"][key]}
    try:
        return build_ticket_page_spec(contract, mapping, patch or {"title": base["page"]["title"]}) == {
            key: value for key, value in spec.items() if key != "presentation"
        }
    except (TypeError, ValueError):
        return False


def apply_ticket_patch(base: dict[str, Any], patch: object) -> dict[str, Any]:
    """Apply a bounded replacement without changing the trusted base."""
    if not validate_ticket_page_spec(base):
        raise ValueError("提案基准不符合固定合成工单 B 规格")
    candidate = deepcopy(base)
    display = candidate.pop("presentation", {})
    for field, value in normalize_ticket_patch(patch).items():
        if field in TICKET_COPY_LABELS:
            candidate["page"][field] = value
        elif value == TICKET_DISPLAY_DEFAULTS[field]:
            display.pop(field, None)
        else:
            display[field] = value
    if display:
        candidate["presentation"] = {field: display[field] for field in TICKET_DISPLAY_DEFAULTS if field in display}
    return candidate


def ticket_copy_changes(base: dict[str, Any], candidate: dict[str, Any]) -> list[dict[str, str]]:
    """Return canonical, actual field differences between trusted ticket specs."""
    if not validate_ticket_page_spec(base) or not validate_ticket_page_spec(candidate):
        raise ValueError("只能审阅固定合成工单 B 规格")
    changes = [
        {"field": field, "label": label, "before": base["page"][field], "after": candidate["page"][field]}
        for field, label in TICKET_COPY_LABELS.items()
        if base["page"][field] != candidate["page"][field]
    ]
    previous = {**TICKET_DISPLAY_DEFAULTS, **base.get("presentation", {})}
    current = {**TICKET_DISPLAY_DEFAULTS, **candidate.get("presentation", {})}
    for field, label in TICKET_DISPLAY_LABELS.items():
        if previous[field] != current[field]:
            values = TICKET_DISPLAY_VALUES[field]
            changes.append({"field": field, "label": label, "before": values[previous[field]], "after": values[current[field]]})
    return changes


def ticket_observation(base: dict[str, Any], requirement: str = "", *, include_existing_display: bool = True) -> dict[str, Any]:
    if not validate_ticket_page_spec(base):
        raise ValueError("提案基准不符合固定合成工单 B 规格")
    observation = {**TICKET_OBSERVATION, "currentCopy": {key: base["page"][key] for key in sorted(_ALLOWED_PAGE_FIELDS)}}
    if (include_existing_display and base.get("presentation")) or _uses_display(_display_clauses(requirement.strip().removesuffix("。"))):
        observation["currentDisplay"] = {**TICKET_DISPLAY_DEFAULTS, **base.get("presentation", {})}
    return observation


def ticket_proposal_for_spec(requirement: str, base: dict[str, Any], adapter: ModelAdapter) -> PageSpecProposal:
    document, mapping = ticket_inputs()
    return propose_ticket_page_spec(requirement, parse_openapi_contract(document), mapping, adapter, base=base)


def propose_ticket_page_spec(
    requirement: str, contract: dict[str, Any], mapping: dict[str, Any], adapter: ModelAdapter,
    *, base: dict[str, Any] | None = None,
) -> PageSpecProposal:
    """Return a ready, clarified, or rejected result for the fixed ticket B page."""
    if not isinstance(requirement, str) or not requirement.strip() or len(requirement) > 2000:
        raise ValueError("页面需求不能为空或超过 2000 个字符")
    expected_document, expected_mapping = ticket_inputs()
    expected_contract = parse_openapi_contract(expected_document)
    if contract != expected_contract or mapping != expected_mapping:
        raise ValueError("自然语言提案仅支持仓库内固定合成工单契约与映射")
    if base is None:
        base = build_page_spec(contract, mapping, layout="split")
    call = adapter.next_call("ticket_page_spec", requirement.strip(), ticket_observation(base, requirement))
    return ticket_proposal_from_call(contract, mapping, call, base=base)


def ticket_proposal_from_call(contract: dict[str, Any], mapping: dict[str, Any], call: ToolCall,
                              *, base: dict[str, Any]) -> PageSpecProposal:
    if (not isinstance(call, ToolCall) or call.name != "ticket_spec_decision"
            or not isinstance(call.arguments, dict) or set(call.arguments) - {"status", "question", "page", "presentation"}):
        raise ValueError("模型未返回有效的 PageSpec 决策")
    status, question, patch = (call.arguments.get(field) for field in ("status", "question", "page"))
    display = call.arguments.get("presentation", {})
    if (status == "clarification_required" and display == {} and patch in (None, {}) and isinstance(question, str)
            and question.strip() and len(question) <= 160 and not any(ord(char) < 32 for char in question)):
        return PageSpecProposal("clarification_required", None, question.strip())
    if status == "rejected" and question is None and display == {} and patch in (None, {}):
        return PageSpecProposal("rejected", None, None)
    if status != "ready" or question is not None:
        raise ValueError("PageSpec 决策状态无效")
    expected_document, expected_mapping = ticket_inputs()
    if contract != parse_openapi_contract(expected_document) or mapping != expected_mapping:
        raise ValueError("自然语言提案仅支持仓库内固定合成工单契约与映射")
    if (not isinstance(patch, dict) or set(patch) - _ALLOWED_PAGE_FIELDS
            or not isinstance(display, dict) or display.keys() - TICKET_DISPLAY_DEFAULTS.keys()
            or not (patch or display)):
        raise ValueError("页面展示提案包含未知字段或为空")
    spec = apply_ticket_patch(base, [
        {"path": f"/{section}/{field}", "value": value}
        for section, replacements in (("page", patch), ("presentation", display))
        for field, value in replacements.items()
    ])
    if spec == base:
        raise ValueError("页面展示提案没有实际改动")
    return PageSpecProposal("ready", spec, None)
