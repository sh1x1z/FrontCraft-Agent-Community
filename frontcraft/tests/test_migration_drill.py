import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from engine.contracts import parse_openapi_contract
from engine.page_spec import build_page_spec
from engine.trusted_ticket import ticket_spec
from generator.migration_drill import ticket_project_files

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "tickets"


class TicketMigrationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name) / "export"
        self.child_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    def inputs(self):
        contract = json.loads((FIXTURE / "tickets.openapi.json").read_text(encoding="utf-8-sig"))
        mapping = json.loads((FIXTURE / "page-mapping.json").read_text(encoding="utf-8-sig"))
        return contract, mapping

    def test_ticket_contract_builds_explicit_nested_records_spec(self):
        contract, mapping = self.inputs()
        spec = build_page_spec(parse_openapi_contract(contract), mapping)

        self.assertEqual(spec["pagination"]["recordsPath"], "data.records")
        self.assertEqual(spec["pagination"]["totalPath"], "totalCount")
        self.assertEqual(spec["api"], {"listPath": "/api/tickets", "detailPath": "/api/tickets/{id}"})
        self.assertEqual(spec["bindings"]["id"], "ticketKey")
        self.assertEqual(spec["filters"][1]["options"], ["OPEN", "CLOSED"])
        self.assertEqual(spec["page"]["title"], "工单管理")

    def test_exported_mock_and_zip_are_ticket_specific_without_document_copy(self):
        result = subprocess.run(
            [sys.executable, "-m", "generator.migration_drill", "--output", str(self.output)],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=self.child_env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        export = self.output / "tickets"
        app = (export / "src" / "App.vue").read_text(encoding="utf-8")
        vite = (export / "vite.config.ts").read_text(encoding="utf-8")
        self.assertIn('"recordsPath":"data.records"', app)
        self.assertIn("/api/tickets", vite)
        self.assertIn("setAt(payload, pageSpec.pagination.recordsPath", vite)
        self.assertIn("TCK-104", (export / "tickets.json").read_text(encoding="utf-8"))
        rendered_copy = app + vite + (export / "README.md").read_text(encoding="utf-8") + (export / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("文档", rendered_copy)

        with ZipFile(self.output / "tickets.zip") as archive:
            self.assertIn("tickets.json", archive.namelist())
            self.assertNotIn("documents.json", archive.namelist())
            self.assertEqual(archive.read("src/App.vue"), (export / "src" / "App.vue").read_bytes())

    def test_ticket_project_accepts_only_valid_presentation_page_spec(self):
        spec = ticket_spec()
        spec["page"]["title"] = "值班工单"
        files = ticket_project_files(spec)
        self.assertIn("值班工单", files["src/App.vue"])

        invalid = ticket_spec()
        invalid["api"]["listPath"] = "https://example.invalid/tickets"
        with self.assertRaises(ValueError):
            ticket_project_files(invalid)

    def test_export_is_reproducible_and_lock_matches_package_metadata(self):
        second_output = self.output.with_name("second-export")
        for output in (self.output, second_output):
            result = subprocess.run(
                [sys.executable, "-m", "generator.migration_drill", "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=self.child_env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        first_zip = self.output / "tickets.zip"
        second_zip = second_output / "tickets.zip"
        self.assertEqual(first_zip.read_bytes(), second_zip.read_bytes())
        package = json.loads((self.output / "tickets" / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((self.output / "tickets" / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(package["name"], lock["name"])
        self.assertEqual(package["name"], lock["packages"][""]["name"])
        self.assertEqual(package["dependencies"], lock["packages"][""]["dependencies"])
        self.assertEqual(package["devDependencies"], lock["packages"][""]["devDependencies"])

    def test_export_refuses_to_overwrite_existing_output(self):
        self.output.mkdir(parents=True)
        sentinel = self.output / "tickets.zip"
        sentinel.write_bytes(b"owned")
        result = subprocess.run(
            [sys.executable, "-m", "generator.migration_drill", "--output", str(self.output)],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=self.child_env,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(sentinel.read_bytes(), b"owned")


if __name__ == "__main__":
    unittest.main()
