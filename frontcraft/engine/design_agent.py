"""Bounded design tools for the offline documents workflow."""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic
from typing import Any, Protocol

from engine.page_spec import PageSpecError, build_page_spec


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]


class ModelAdapter(Protocol):
    def next_call(self, stage: str, instruction: str, observation: dict[str, Any]) -> ToolCall: ...


class FixedAdapter:
    def next_call(self, stage: str, instruction: str, observation: dict[str, Any]) -> ToolCall:
        if stage == "design":
            if not observation:
                return ToolCall("inspect_contract", {})
            return ToolCall("propose_variants", {"layouts": ["split", "table-drawer"]})
        supported = ("突出失败原因", "让失败原因更醒目", "让失败原因更醒目，窄屏换成抽屉，保留现在的筛选")
        if stage != "edit" or not isinstance(instruction, str) or instruction.strip().rstrip("。") not in supported:
            raise ValueError("固定响应仅支持“突出失败原因”或“让失败原因更醒目”")
        return ToolCall("render_revision", {"path": "/detail/emphasizeFailure", "value": True})


class BudgetExceeded(ValueError):
    """A design round has exhausted its call or elapsed-time allowance."""


class _Round:
    def __init__(self, adapter: ModelAdapter, max_calls: int, max_seconds: float):
        self.adapter = adapter
        self.remaining = max_calls
        self.deadline = monotonic() + max_seconds

    def check_time(self) -> None:
        if monotonic() >= self.deadline:
            raise BudgetExceeded("本轮活动时间已达上限，未保存超时结果")

    def request(self, stage: str, instruction: str, observation: dict[str, Any]) -> ToolCall:
        self.check_time()
        if self.remaining <= 0:
            raise BudgetExceeded("本轮工具调用次数已达上限")
        self.remaining -= 1
        call = self.adapter.next_call(stage, instruction, observation)
        self.check_time()
        return call


class DesignAgent:
    max_calls = 20
    max_seconds = 600

    def __init__(self, adapter: ModelAdapter):
        self.adapter = adapter

    def propose(self, requirement: str, contract: dict, mapping: dict) -> tuple[list[dict], list[dict]]:
        budget = _Round(self.adapter, self.max_calls, self.max_seconds)
        inspect = budget.request("design", requirement, {})
        if inspect != ToolCall("inspect_contract", {}):
            raise ValueError("Expected inspect_contract without arguments")
        operations = []
        for role in ("list_operation", "detail_operation"):
            operation = mapping.get(role)
            if not isinstance(operation, str) or operation not in contract["operations"]:
                raise PageSpecError("Operation does not exist", f"#/mapping/{role}")
            operations.append(operation)
        trace = [{"tool": inspect.name, "input": "当前契约 · 列表与详情映射", "result": "、".join(operations)}]
        proposal = budget.request("design", requirement, {"operations": operations})
        if proposal != ToolCall("propose_variants", {"layouts": ["split", "table-drawer"]}):
            raise ValueError("Expected propose_variants with B and A layouts")
        specs = [build_page_spec(contract, mapping, layout) for layout in proposal.arguments["layouts"]]
        trace.append({"tool": proposal.name, "input": "同一契约 · 两种布局", "result": "B 列表分栏、A 表格抽屉"})
        budget.check_time()
        return specs, trace

    def edit(self, instruction: str, base: dict) -> tuple[dict, list[dict]]:
        budget = _Round(self.adapter, self.max_calls, self.max_seconds)
        call = budget.request("edit", instruction, {"layout": base["layout"]})
        if (not isinstance(call, ToolCall) or call.name != "render_revision"
                or not isinstance(call.arguments, dict) or set(call.arguments) != {"path", "value"}
                or call.arguments["path"] != "/detail/emphasizeFailure" or call.arguments["value"] is not True):
            raise ValueError("Invalid render_revision patch")
        spec = {**base, "detail": {**base["detail"], "emphasizeFailure": True}}
        trace = [{"tool": call.name, "input": call.arguments["path"], "result": "已启用失败原因强调样式"}]
        budget.check_time()
        return spec, trace
