"""Pin the public v1 questions, answers and reference request sequence before trials."""

import json
import unittest
from collections import Counter

from evals.ticket_trial_manifest import digest, manifest, public_cases


class TicketReleaseSuiteTests(unittest.TestCase):
    def test_live_revision_changes_only_instructions_across_all_turns(self):
        updated = manifest(live_revision=True)
        self.assertEqual(len(updated), 22)
        for old, new in zip(manifest(), updated, strict=True):
            with self.subTest(turn=new["key"]):
                self.assertEqual((old["key"], old["baseSha256"]), (new["key"], new["baseSha256"]))
                self.assertNotEqual(old["requestSha256"], new["requestSha256"])
                payload = new["payload"]
                self.assertIn("unsupported", payload["instructions"])
                self.assertEqual({**payload, "instructions": old["payload"]["instructions"]}, old["payload"])
                self.assertEqual(set(json.loads(payload["input"])),
                                 {"instruction", "operations", "layout", "fields", "currentCopy"})

    def test_frozen_questions_answers_and_payload_sequence(self):
        cases = public_cases()
        self.assertEqual(digest(cases), "05d0df59231d5aefc10b79dd66b6bf3186029b0a262243660081b988e9ea5fe2")
        self.assertEqual(len(cases), 16)
        counts = Counter(turn["status"] for case in cases for turn in case["turns"])
        self.assertEqual(counts, {"ready": 12, "clarification_required": 5, "rejected": 5})
        references = [{key: value for key, value in row.items() if key != "payload"} for row in manifest()]
        self.assertEqual(len({row["key"] for row in references}), 22)
        self.assertEqual(digest(references), "980ed6eca7eb9784f3e035ef5cb2fb8a8e5f791db05a554f014fb169e3b72b81")
