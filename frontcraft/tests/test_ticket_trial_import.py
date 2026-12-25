import json
import unittest

from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_import import FIXTURES, bound_reply
from evals.ticket_trial_manifest import manifest


class TrialImportTests(unittest.TestCase):
    def setUp(self):
        self.raw = (FIXTURES / "P13.1.json").read_bytes()
        self.row = next(row for row in manifest() if row["key"] == "P13.1")
        self.base = ticket_spec()

    def test_matching_fixture_has_explicit_local_origin(self):
        reply = bound_reply(self.raw, self.row["key"], self.base)
        self.assertEqual(reply["status"], "completed")
        self.assertEqual(json.loads(self.raw)["source"], "local-synthetic")

    def test_rejects_mislabelled_or_unbound_fixtures(self):
        for field, value in (("source", "provider"), ("key", "P13.2"), ("requestSha256", "0" * 64),
                             ("baseSha256", "1" * 64), ("unexpected", True)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                altered = {**json.loads(self.raw), field: value}
                bound_reply(json.dumps(altered).encode(), "P13.1", self.base)
        with self.assertRaises(ValueError):
            bound_reply(self.raw, "P13.2", self.base)
        self.base["page"]["title"] = "不同基准"
        with self.assertRaises(ValueError):
            bound_reply(self.raw, "P13.1", self.base)

    def test_import_is_a_proposal_only_and_preserves_confirmed_copy(self):
        from evals.ticket_trial_import import import_proposal

        original = ticket_spec()
        first = import_proposal(self.raw, "P13.1", self.base)
        self.assertEqual(self.base, original)
        self.assertEqual(first.spec["page"]["title"], "冬季值守")
        second = import_proposal((FIXTURES / "P13.2.json").read_bytes(), "P13.2", first.spec)
        self.assertEqual(second.spec["page"]["title"], "冬季值守")
        self.assertEqual(second.spec["page"]["reasonLabel"], "值守笔记")

    def test_import_rejects_malformed_and_out_of_scope_responses(self):
        from evals.ticket_trial_import import import_proposal

        def check(raw):
            with self.assertRaises(ValueError):
                import_proposal(raw, "P13.1", self.base)

        for raw in (b"{", b"[]" * 33000, b'{"key":1,"key":2}', b"\xff", b"null"):
            check(raw)
        for mutation in ("tool", "extra", "layout", "duplicate", "usage", "empty", "surrogate"):
            with self.subTest(mutation=mutation):
                sample = json.loads(self.raw)
                reply = sample["reply"]
                call = reply["output"][0]
                args = json.loads(call["arguments"])
                if mutation == "tool":
                    call["name"] = "change_layout"
                elif mutation == "extra":
                    call["other"] = 1
                elif mutation == "layout":
                    args["page"]["layout"] = "table"
                elif mutation == "duplicate":
                    reply["output"].append(call)
                elif mutation == "usage":
                    reply["usage"]["output_tokens"] = 257
                elif mutation == "empty":
                    args["page"]["title"] = self.base["page"]["title"]
                else:
                    args["page"]["title"] = "\ud800"
                call["arguments"] = json.dumps(args)
                check(json.dumps(sample).encode())
