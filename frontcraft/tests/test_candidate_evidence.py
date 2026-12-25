import hashlib
import json
import unittest
from pathlib import Path

from evals.candidate_evidence import build_report, capture_source_sha, render_markdown
from evals.ticket_clarification_assist_report import report as assist_report
from evals.ticket_trial_report import compare as ticket_report
from engine.delivery_evidence import summarize_delivery_evidence


class CandidateEvidenceTests(unittest.TestCase):
    def delivery_evidence(self):
        return summarize_delivery_evidence(
            version_id="v1", source_hash="s1", suite_version="suite",
            build={"result": "passed", "stage": "build"},
            browser={"result": "passed", "stage": "browser"},
            export={"result": "passed", "stage": "export"},
        )

    def test_build_report_is_bounded_and_stable_without_delivery(self):
        arguments = {
            "source_sha": "a" * 40,
            "python_tests": {"testsRun": 471, "failures": 0, "errors": 0, "passed": True},
            "ticket": ticket_report(),
            "assist": assist_report(),
        }
        first = build_report(**arguments)
        second = build_report(**arguments)
        self.assertEqual(first, second)
        self.assertEqual(first["sourceSha"], "a" * 40)
        self.assertEqual(first["status"], "offline-evaluation-ready")
        self.assertEqual(first["delivery"]["overall"], "not_run")
        self.assertEqual(first["ticketTrial"]["realModel"]["calls"], 0)
        self.assertEqual(first["release"]["realModelCalls"], 0)
        self.assertFalse(first["release"]["go"])
        rendered = render_markdown(first)
        self.assertIn("offline-evaluation-ready", rendered)
        self.assertIn("a" * 40, rendered)

    def test_delivery_pass_changes_only_local_status(self):
        report = build_report(
            source_sha="a" * 40, python_tests={"testsRun": 471, "failures": 0, "errors": 0, "passed": True},
            ticket=ticket_report(), assist=assist_report(),
            delivery=self.delivery_evidence(),
        )
        self.assertEqual(report["status"], "offline-ready")
        self.assertFalse(report["release"]["go"])

    def test_forged_delivery_hash_is_rejected(self):
        delivery = self.delivery_evidence()
        delivery["evidenceHash"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "交付证据"):
            build_report(
                source_sha="a" * 40, python_tests={"testsRun": 471, "failures": 0, "errors": 0, "passed": True},
                ticket=ticket_report(), assist=assist_report(), delivery=delivery,
            )

    def test_rehashed_delivery_with_inconsistent_stage_conclusion_is_rejected(self):
        delivery = self.delivery_evidence()
        delivery["overall"] = "failed"
        payload = {key: value for key, value in delivery.items() if key != "evidenceHash"}
        delivery["evidenceHash"] = hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        with self.assertRaisesRegex(ValueError, "交付证据"):
            build_report(
                source_sha="a" * 40, python_tests={"testsRun": 471, "failures": 0, "errors": 0, "passed": True},
                ticket=ticket_report(), assist=assist_report(), delivery=delivery,
            )

    def test_delivery_with_missing_stage_or_private_path_is_rejected(self):
        for mutation in ("missing-stage", "private-path"):
            with self.subTest(mutation=mutation):
                delivery = self.delivery_evidence()
                if mutation == "missing-stage":
                    del delivery["stages"]["export"]
                else:
                    delivery["stages"]["export"]["archivePath"] = "C:/private/export.zip"
                with self.assertRaisesRegex(ValueError, "交付证据"):
                    build_report(
                        source_sha="a" * 40, python_tests={"testsRun": 471, "failures": 0, "errors": 0, "passed": True},
                        ticket=ticket_report(), assist=assist_report(), delivery=delivery,
                    )

    def test_candidate_release_gates_stay_closed_after_offline_success(self):
        report = build_report(
            source_sha="a" * 40, python_tests={"testsRun": 494, "failures": 0, "errors": 0, "passed": True},
            ticket=ticket_report(), assist=assist_report(), delivery=self.delivery_evidence(),
        )
        self.assertEqual(report["status"], "offline-ready")
        self.assertEqual(report["release"], {
            "providerHardCapVerified": False,
            "realCallApproved": False,
            "realModelCalls": 0,
            "realModelEvaluated": False,
            "formalReleaseApproved": False,
            "go": False,
        })
        report["release"]["go"] = True
        next_report = build_report(
            source_sha="a" * 40, python_tests={"testsRun": 494, "failures": 0, "errors": 0, "passed": True},
            ticket=ticket_report(), assist=assist_report(), delivery=self.delivery_evidence(),
        )
        self.assertFalse(next_report["release"]["go"])

    def test_source_sha_capture_rejects_dirty_checkout(self):
        from subprocess import CompletedProcess

        results = iter((
            CompletedProcess([], 0, "b" * 40 + "\n", ""),
            CompletedProcess([], 0, " M frontcraft/evals/candidate_evidence.py\n", ""),
        ))
        with self.assertRaisesRegex(ValueError, "干净 Git 工作树"):
            capture_source_sha(Path("."), run=lambda *args, **kwargs: next(results))

    def test_source_sha_capture_returns_verified_clean_head(self):
        from subprocess import CompletedProcess

        results = iter((
            CompletedProcess([], 0, "c" * 40 + "\n", ""),
            CompletedProcess([], 0, "", ""),
        ))
        source_sha = capture_source_sha(Path("."), run=lambda *args, **kwargs: next(results))
        self.assertEqual(source_sha, "c" * 40)

    def test_invalid_source_sha_is_rejected(self):
        with self.assertRaises(ValueError):
            build_report(
                source_sha="not-a-commit", python_tests={"testsRun": 1, "failures": 0,
                "errors": 0, "passed": True}, ticket=ticket_report(), assist=assist_report(),
            )

    def test_real_model_evidence_is_rejected(self):
        ticket = ticket_report()
        ticket["realModel"] = {"status": "completed", "calls": 1, "metrics": {}}
        with self.assertRaises(ValueError):
            build_report(
                source_sha="a" * 40, python_tests={"testsRun": 471, "failures": 0, "errors": 0, "passed": True},
                ticket=ticket, assist=assist_report(),
            )
