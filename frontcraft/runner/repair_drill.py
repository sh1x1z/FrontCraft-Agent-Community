"""Run the bounded, fixed-fixture M3-C repair drill offline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from generator import document_spec
from runner.browser import BrowserCheck
from runner.build import DockerBuild
from runner.repair import FIXTURES, RepairExercise


def main() -> int:
    parser = argparse.ArgumentParser(description="运行固定 B 文档样例的离线故障修复演练")
    parser.add_argument("--fixture", choices=sorted(FIXTURES), required=True)
    parser.add_argument("--npm-cache", type=Path, required=True)
    parser.add_argument("--playwright-path", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    report = RepairExercise(
        DockerBuild(args.npm_cache),
        BrowserCheck(args.npm_cache, args.evidence, args.playwright_path),
    ).run(document_spec("split"), args.fixture)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] in {"passed", "stopped"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
