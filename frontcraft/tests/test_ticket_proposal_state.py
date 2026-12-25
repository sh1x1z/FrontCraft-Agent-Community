import unittest

from engine.ticket_proposal_state import TicketProposalConflict, TicketProposalState


class TicketProposalStateTests(unittest.TestCase):
    def test_generation_clarification_and_rejection_are_distinct(self):
        for result in ("ready", "clarification_required", "rejected"):
            with self.subTest(result=result):
                state = TicketProposalState().transition(
                    "proposal", {"status": result, "has_spec": result == "ready"}
                )
                self.assertEqual(state.status, result)

    def test_result_and_spec_must_match(self):
        for result, has_spec in (
            ("ready", False), ("clarification_required", True), ("rejected", True),
        ):
            with self.subTest(result=result):
                with self.assertRaises(TicketProposalConflict):
                    TicketProposalState().transition(
                        "proposal", {"status": result, "has_spec": has_spec}
                    )

    def test_cancel_and_recover_keep_the_previous_boundary(self):
        original = TicketProposalState().transition(
            "proposal", {"status": "clarification_required", "has_spec": False}
        )
        cancelled = original.transition("cancel")
        self.assertEqual((cancelled.status, cancelled.restored_from),
                         ("cancelled", "clarification_required"))
        recovered = cancelled.transition("recover")
        self.assertEqual((recovered.status, recovered.restored_from),
                         ("recovered", "cancelled"))
        resumed = recovered.transition(
            "proposal", {"status": "ready", "has_spec": True}
        )
        self.assertEqual(resumed.status, "ready")

    def test_cancelled_state_cannot_accept_a_new_proposal_without_recovery(self):
        cancelled = TicketProposalState().transition(
            "proposal", {"status": "rejected", "has_spec": False}
        ).transition("cancel")
        with self.assertRaises(TicketProposalConflict):
            cancelled.transition("proposal", {"status": "ready", "has_spec": True})

    def test_reset_returns_to_idle_and_invalid_events_are_rejected(self):
        ready = TicketProposalState().transition(
            "proposal", {"status": "ready", "has_spec": True}
        )
        self.assertEqual(ready.transition("reset"), TicketProposalState())
        for state in (TicketProposalState(), ready):
            with self.subTest(state=state), self.assertRaises(TicketProposalConflict):
                state.transition("unknown")
