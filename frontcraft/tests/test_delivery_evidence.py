import hashlib
import json
import unittest

from engine.delivery_evidence import summarize_delivery_evidence


class DeliveryEvidenceTests(unittest.TestCase):
    def test_unifies_build_browser_and_export_with_stable_hash(self):
        arguments = {
            "version_id": "version-1",
            "source_hash": "source-1",
            "suite_version": "ticket-page-spec-v2",
            "build": {"result": "passed", "stage": "build", "projectHash": "project-1",
                      "rawLog": "must not be retained"},
            "browser": {"result": "passed", "stage": "browser", "projectHash": "project-1",
                        "evidenceId": "evidence-1"},
            "export": {"result": "passed", "stage": "export", "archivePath": "private-path"},
        }
        first = summarize_delivery_evidence(**arguments)
        second = summarize_delivery_evidence(**arguments)
        self.assertEqual(first, second)
        self.assertEqual(first["overall"], "passed")
        self.assertEqual(first["stages"]["build"]["projectHash"], "project-1")
        self.assertNotIn("rawLog", json.dumps(first))
        self.assertNotIn("archivePath", json.dumps(first))
        payload = {key: value for key, value in first.items() if key != "evidenceHash"}
        expected = hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        self.assertEqual(first["evidenceHash"], expected)

    def test_not_run_export_is_distinct_from_passed_delivery(self):
        result = summarize_delivery_evidence(
            version_id="version-1", source_hash="source-1", suite_version="suite",
            build={"result": "passed", "stage": "build"},
            browser={"result": "passed", "stage": "browser"},
        )
        self.assertEqual(result["overall"], "not_run")
        self.assertEqual(result["stages"]["export"]["result"], "not_run")

    def test_failed_or_blocked_stage_dominates_summary(self):
        for status, expected in (("blocked", "blocked"), ("failed", "failed")):
            with self.subTest(status=status):
                result = summarize_delivery_evidence(
                    version_id="version-1", source_hash="source-1", suite_version="suite",
                    build={"result": status, "stage": "build"},
                    browser=None,
                )
                self.assertEqual(result["overall"], expected)

    def test_stage_evidence_is_bounded_and_strict(self):
        with self.assertRaises(ValueError):
            summarize_delivery_evidence(
                version_id="version-1", source_hash="source-1", suite_version="suite",
                build={"result": "passed", "stage": "build", "projectHash": 1},
                browser=None,
            )
        with self.assertRaises(ValueError):
            summarize_delivery_evidence(
                version_id="version-1", source_hash="source-1", suite_version="suite",
                build={"result": "unknown", "stage": "build"}, browser=None,
            )
