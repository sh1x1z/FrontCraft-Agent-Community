import hashlib
import json
import unittest
from unittest.mock import patch

from engine.deepseek import request_body
from evals.ticket_trial_manifest import manifest


class TrialManifestTests(unittest.TestCase):
    def test_fixed_payloads_without_transport_or_answers(self):
        with patch("socket.socket.connect", side_effect=AssertionError):
            rows = manifest()
            self.assertEqual(rows, manifest())
        self.assertEqual(len(rows), 22)
        self.assertEqual(hashlib.sha256(request_body(rows)).hexdigest(),
                         "a0d21b4005a099fbf36b97db8b26ceaa785fd24785cad5dd0480aef9be603fa6")
        self.assertEqual(len({row["requestSha256"] for row in rows}), 22)
        for row in rows:
            payload = row["payload"]
            self.assertEqual(row["requestSha256"], hashlib.sha256(request_body(payload)).hexdigest())
            self.assertEqual(set(json.loads(payload["input"])),
                             {"instruction", "operations", "layout", "fields", "currentCopy"})
            self.assertFalse(payload["store"])
        second = next(r for r in rows if r["key"] == "P13.2")
        self.assertEqual(json.loads(second["payload"]["input"])["currentCopy"]["title"], "冬季值守")
        self.assertNotIn("值守笔记", second["payload"]["instructions"])
