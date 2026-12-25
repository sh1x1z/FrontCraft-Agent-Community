"""Build the fixed B project, then verify it against the loopback sample API."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from generator import document_spec
from runner.browser import BrowserCheck
from runner.build import DockerBuild


def run_drill(cache: Path, playwright_path: Path, evidence: Path, *, chrome: Path | None = None) -> dict[str, Any]:
    spec = document_spec("split")
    build = DockerBuild(cache)(spec)
    report: dict[str, Any] = {"build": build, "browser": None, "status": "blocked"}
    if build.get("result") != "passed":
        report["summary"] = "固定 B 工程构建未通过，未启动浏览器与样例 API"
        return report

    options = {"chrome": chrome} if chrome else {}
    browser = BrowserCheck(cache, evidence, playwright_path, **options)(
        spec, build_project_hash=build["projectHash"], api_mode="local-sample"
    )
    report.update(browser=browser, status=browser["result"], summary=browser["summary"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="先构建固定 B 工程，再使用本机样例 API 验收 T11")
    parser.add_argument("--npm-cache", type=Path, required=True)
    parser.add_argument("--playwright-path", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    report = run_drill(args.npm_cache, args.playwright_path, args.evidence)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
