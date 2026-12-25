import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "apps" / "workbench"


class WorkbenchProjectTests(unittest.TestCase):
    def test_workbench_has_pinned_build_files_and_fixed_flow_copy(self):
        package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        app = (ROOT / "src" / "App.vue").read_text(encoding="utf-8")

        self.assertEqual(package["dependencies"]["vue"], "3.5.47")
        self.assertEqual(package["devDependencies"]["vite"], "8.4.4")
        self.assertIn("开始设计", app)
        self.assertIn("waiting_decision", app)
        self.assertIn("layout-choice", app)
        self.assertIn("text/event-stream", app)
        self.assertIn("restoreRun", app)
        self.assertIn("localStorage", app)
        self.assertIn("固定响应", app)
        self.assertIn("'/api'", app)
        self.assertTrue((ROOT / "package-lock.json").exists())
        self.assertTrue((ROOT / "vite.config.ts").exists())
        vite = (ROOT / "vite.config.ts").read_text(encoding="utf-8")
        self.assertIn("proxy", vite)
        self.assertIn("/api", vite)


if __name__ == "__main__":
    unittest.main()
