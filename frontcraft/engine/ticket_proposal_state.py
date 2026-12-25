"""Strict offline state machine for a ticket PageSpec proposal."""

from dataclasses import dataclass


class TicketProposalConflict(ValueError):
    """An event cannot be applied to the current proposal state."""


_RESULT_STATES = {"ready", "clarification_required", "rejected"}
_ACTIVE_STATES = {"ready", "clarification_required", "rejected", "recovered"}


@dataclass(frozen=True)
class TicketProposalState:
    status: str = "idle"
    restored_from: str | None = None

    def transition(self, event: str, outcome: dict | None = None) -> "TicketProposalState":
        if event == "proposal":
            if self.status not in {"idle", *_ACTIVE_STATES}:
                raise TicketProposalConflict("已取消的提案不能直接提交，需先恢复或重新开始")
            if not isinstance(outcome, dict) or outcome.get("status") not in _RESULT_STATES:
                raise TicketProposalConflict("提案结果状态无效")
            result = outcome["status"]
            has_spec = outcome.get("has_spec", result == "ready")
            if type(has_spec) is not bool or has_spec != (result == "ready"):
                raise TicketProposalConflict("提案状态与 PageSpec 结果不一致")
            return TicketProposalState(result)

        if event == "cancel":
            if self.status == "idle":
                raise TicketProposalConflict("没有可取消的提案")
            return TicketProposalState("cancelled", self.status)

        if event == "recover":
            if self.status == "idle":
                raise TicketProposalConflict("没有可恢复的提案")
            return TicketProposalState("recovered", self.status)

        if event == "reset":
            if self.status == "idle":
                raise TicketProposalConflict("提案已经是初始状态")
            return TicketProposalState()

        raise TicketProposalConflict("不支持的提案状态事件")
