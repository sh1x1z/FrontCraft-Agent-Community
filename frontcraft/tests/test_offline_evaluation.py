import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "evals/scenarios.json"


def evaluation_record(**overrides):
    return {
        "source": "fixture",
        "strategy": "B",
        "caseId": "basic-documents",
        "repeat": 1,
        "firstBuild": "passed",
        "finalBuild": "passed",
        "firstTask": "passed",
        "finalTask": "passed",
        "repairAttempted": False,
        **overrides,
    }


class OfflineEvaluationTests(unittest.TestCase):
    def run_cli(self, records, *flags):
        with TemporaryDirectory() as directory:
            report = Path(directory) / "synthetic-results.json"
            report.write_text(json.dumps(records), encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "evals.offline_summary", "--input", str(report), *flags],
                cwd=ROOT, capture_output=True, encoding="utf-8", timeout=10, check=False,
            )

    def summarize(self, records):
        process = self.run_cli(records)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(process.stderr, "")
        return json.loads(process.stdout)

    def test_scenarios_pin_six_unique_cases_with_local_inputs_and_independent_checks(self):
        self.assertTrue(SCENARIOS.is_file(), "missing fixed scenario manifest")
        scenarios = json.loads(SCENARIOS.read_text(encoding="utf-8"))
        self.assertCountEqual([scenario["id"] for scenario in scenarios], [
            "basic-documents", "ambiguous-status", "long-name", "empty-list",
            "edit-preserving-query", "ticket-migration",
        ])
        for scenario in scenarios:
            with self.subTest(case_id=scenario["id"]):
                self.assertTrue(scenario["requirement"].strip())
                self.assertIsInstance(scenario["inputs"], list)
                self.assertTrue(scenario["inputs"])
                for path in scenario["inputs"]:
                    self.assertFalse(Path(path).is_absolute(), path)
                    input_path = (ROOT / path).resolve()
                    self.assertTrue(input_path.is_relative_to(ROOT) and input_path.is_file(), path)
                self.assertIsInstance(scenario["checks"], list)
                self.assertTrue(scenario["checks"])
                self.assertTrue(all(isinstance(check, str) and check.strip() for check in scenario["checks"]))

    def test_stage_rates_count_no_artifact_failures_but_not_blocked_or_unexecuted_stages(self):
        records = [
            evaluation_record(),
            evaluation_record(repeat=2, firstBuild="failed", finalBuild="failed", firstTask="failed", finalTask="failed"),
            evaluation_record(repeat=3, firstBuild="blocked", finalBuild="blocked", firstTask="blocked", finalTask="blocked"),
            evaluation_record(repeat=4, firstBuild="not_run", finalBuild="not_run", firstTask="not_run", finalTask="not_run"),
        ]
        group = self.summarize(records)["fixture"]["B"]
        self.assertEqual(group["runs"], 4)
        metrics = {"passed": 1, "failed": 1, "blocked": 1, "not_run": 1, "denominator": 2, "rate": 0.5}
        for stage in ("firstBuild", "finalBuild", "firstTask", "finalTask"):
            self.assertEqual(group[stage], metrics)

    def test_repair_rate_counts_only_confirmed_initial_failures_with_a_final_conclusion(self):
        records = [
            evaluation_record(repeat=1, firstBuild="failed", firstTask="not_run", repairAttempted=True),
            evaluation_record(repeat=2, firstTask="failed", repairAttempted=True),
            evaluation_record(repeat=3, firstTask="failed", finalTask="failed"),
            evaluation_record(repeat=4, firstTask="failed", finalBuild="blocked", finalTask="not_run", repairAttempted=True),
            evaluation_record(repeat=5, firstTask="failed", finalBuild="not_run", finalTask="not_run"),
            evaluation_record(repeat=6),
            evaluation_record(repeat=7, firstBuild="not_run", firstTask="not_run", repairAttempted=True),
        ]
        repair = self.summarize(records)["fixture"]["B"]["repair"]
        self.assertEqual(repair, {"passed": 2, "denominator": 3, "rate": 2 / 3})

    def test_sources_and_strategies_are_reported_separately_and_zero_denominators_are_null(self):
        records = [
            evaluation_record(),
            evaluation_record(strategy="A"),
            evaluation_record(source="fault_injection", firstBuild="blocked", finalBuild="not_run"),
        ]
        summary = self.summarize(records)
        self.assertEqual(set(summary), {"fixture", "fault_injection"})
        self.assertEqual(set(summary["fixture"]), {"A", "B"})
        self.assertEqual(summary["fixture"]["B"]["firstBuild"]["passed"], 1)
        self.assertEqual(summary["fixture"]["B"]["repair"], {"passed": 0, "denominator": 0, "rate": None})
        self.assertEqual(set(summary["fault_injection"]), {"B"})
        group = summary["fault_injection"]["B"]
        self.assertEqual(group["firstBuild"]["blocked"], 1)
        self.assertEqual(group["finalBuild"]["not_run"], 1)
        self.assertEqual(group["firstBuild"]["denominator"], 0)
        self.assertIsNone(group["firstBuild"]["rate"])
        self.assertIsNone(group["finalBuild"]["rate"])
        self.assertEqual(self.summarize([]), {})

    def test_cli_uses_only_the_selected_suite_manifest(self):
        extended = evaluation_record(caseId="missing-status-labels", firstBuild="not_run", finalBuild="not_run")
        flags = ("--suite", "extended")
        process = self.run_cli([extended], *flags)
        self.assertEqual(process.returncode, 0, process.stderr)
        group = json.loads(process.stdout)["fixture"]["B"]
        self.assertEqual(group["finalTask"]["denominator"], 1)
        self.assertIsNone(group["finalBuild"]["rate"])
        for records, selection in [([extended], ()), ([extended, evaluation_record()], flags)]:
            with self.subTest(selection=selection):
                rejected = self.run_cli(records, *selection)
                self.assertEqual(rejected.returncode, 2, rejected.stderr)
                self.assertEqual(rejected.stdout, "")
                self.assertIn("caseId", rejected.stderr)

    def test_invalid_records_are_rejected_without_a_partial_report(self):
        cases = [
            ([evaluation_record(), evaluation_record(finalBuild="failed")], "duplicate"),
            ([evaluation_record(), evaluation_record(source="live")], "source"),
            ([evaluation_record(caseId="unknown-case")], "caseId"),
            ([evaluation_record(strategy="split")], "strategy"),
            ([evaluation_record(firstBuild="success")], "firstBuild"),
            ([evaluation_record(finalTask=[])], "finalTask"),
            ([evaluation_record(repeat=0)], "repeat"),
            ([evaluation_record(repeat=True)], "repeat"),
            ([evaluation_record(repairAttempted=1)], "repairAttempted"),
            ([evaluation_record(command="not part of the report")], "fields"),
            (evaluation_record(), "array"),
        ]
        for records, diagnostic in cases:
            with self.subTest(records=records):
                process = self.run_cli(records)
                self.assertEqual(process.returncode, 2, process.stderr)
                self.assertEqual(process.stdout, "")
                self.assertIn(diagnostic, process.stderr)
