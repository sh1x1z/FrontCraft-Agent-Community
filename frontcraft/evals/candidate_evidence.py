"""Build a bounded, reproducible offline candidate evidence report."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path
from typing import Any

from engine.delivery_evidence import summarize_delivery_evidence
from evals.ticket_clarification_assist_report import report as clarification_assist_report
from evals.ticket_trial_report import compare as ticket_trial_report
from evals.release_status import CANDIDATE_RELEASE_STATUS


SCHEMA = "frontcraft-candidate-evidence-v2"


def capture_source_sha(root: Path | None = None, *, run=None) -> str:
    """Return HEAD only when the source checkout is clean and Git can verify it."""
    root = root or Path(__file__).parents[2]
    run = run or subprocess.run
    revision = run(["git", "rev-parse", "--verify", "HEAD"], cwd=root,
                   capture_output=True, text=True, check=False)
    status = run(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=root,
                 capture_output=True, text=True, check=False)
    source_sha = revision.stdout.strip()
    if (revision.returncode != 0 or status.returncode != 0
            or not re.fullmatch(r"[0-9a-f]{40,64}", source_sha)
            or status.stdout.strip()):
        raise ValueError("候选证据要求可验证 SHA 的干净 Git 工作树")
    return source_sha


def run_python_tests() -> dict[str, int | bool]:
    root = Path(__file__).parents[1]
    suite = unittest.defaultTestLoader.discover(str(root / "tests"))
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    return {
        "testsRun": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "passed": result.wasSuccessful(),
    }


def _safe_delivery(value: Any) -> dict[str, Any]:
    if value is None:
        return {"overall": "not_run", "stages": {}}
    fields = {"schema", "versionId", "sourceHash", "suiteVersion", "overall", "stages", "evidenceHash"}
    if not isinstance(value, dict) or value.get("schema") != "ticket-delivery-evidence-v1":
        raise ValueError("交付证据必须是 ticket-delivery-evidence-v1 摘要")
    if set(value) != fields or not isinstance(value.get("stages"), dict):
        raise ValueError("交付证据摘要字段无效")
    stages = value["stages"]
    if set(stages) != {"build", "browser", "export"}:
        raise ValueError("交付证据阶段字段无效")
    try:
        verified = summarize_delivery_evidence(
            version_id=value["versionId"], source_hash=value["sourceHash"],
            suite_version=value["suiteVersion"], build=stages["build"],
            browser=stages["browser"], export=stages["export"],
        )
    except (TypeError, ValueError) as error:
        raise ValueError("交付证据摘要内容无效") from error
    if verified != value:
        raise ValueError("交付证据摘要哈希或阶段结论不匹配")
    return deepcopy(verified)


def build_report(*, source_sha: str, python_tests: dict[str, Any], ticket: dict[str, Any],
                 assist: dict[str, Any], delivery: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{40,64}", source_sha):
        raise ValueError("候选证据必须绑定有效 Git commit SHA")
    real_model = ticket.get("realModel", {})
    if real_model != {"status": "not_run", "calls": 0, "metrics": None}:
        raise ValueError("候选报告只接受未运行真实模型的证据")
    offline_evaluation_ready = bool(
        python_tests.get("passed")
        and ticket.get("offlineRule", {}).get("semanticPass") is True
        and assist.get("boundary", {}).get("realModelCalls") == 0
    )
    safe_delivery = _safe_delivery(delivery)
    status = "offline-ready" if offline_evaluation_ready and safe_delivery.get("overall") == "passed" else (
        "offline-evaluation-ready" if offline_evaluation_ready else "blocked"
    )
    report = {
        "schema": SCHEMA,
        "sourceSha": source_sha,
        "status": status,
        "pythonTests": {key: python_tests[key] for key in ("testsRun", "failures", "errors", "passed")},
        "ticketTrial": {
            "offlineRule": ticket["offlineRule"],
            "simulatedResponses": ticket["simulatedResponses"],
            "realModel": real_model,
        },
        "clarificationAssist": {
            "suite": assist["suite"],
            "boundary": assist["boundary"],
            "scenarios": assist["scenarios"],
        },
        "delivery": safe_delivery,
        "release": dict(CANDIDATE_RELEASE_STATUS),
    }
    digest = hashlib.sha256(json.dumps(
        report, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()
    return {**report, "evidenceHash": digest}


def render_markdown(report: dict[str, Any]) -> str:
    offline = report["ticketTrial"]["offlineRule"]
    simulated = report["ticketTrial"]["simulatedResponses"]
    lines = [
        "# FrontCraft 离线候选证据汇总", "",
        f"- 状态：`{report['status']}`",
        f"- 源码 commit：`{report['sourceSha']}`",
        f"- Python：{report['pythonTests']['testsRun']} 项，passed={report['pythonTests']['passed']}",
        f"- 本地规则：{offline['cases']['passed']}/{offline['cases']['total']} 场景，"
        f"{offline['turns']['passed']}/{offline['turns']['total']} 回合",
        f"- 模拟 Responses：{simulated['cases']['passed']}/{simulated['cases']['total']} 场景，"
        f"{simulated['turns']['passed']}/{simulated['turns']['total']} 回合",
        f"- 真实模型：`{report['ticketTrial']['realModel']['status']}`，调用 "
        f"{report['ticketTrial']['realModel']['calls']} 次",
        f"- 交付证据：`{report['delivery'].get('overall', 'not_run')}`",
        f"- evidenceHash：`{report['evidenceHash']}`", "",
        "本报告只汇总固定合成数据和离线证据；模拟结果不代表真实模型质量。",
        "真实模型调用、上下文外发和正式发布仍需单独批准。", "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--delivery-evidence", type=Path)
    parser.add_argument("--skip-python-tests", action="store_true")
    args = parser.parse_args(argv)
    source_sha = capture_source_sha(Path(__file__).parents[2])
    tests = {"testsRun": 0, "failures": 0, "errors": 0, "passed": False}
    if not args.skip_python_tests:
        tests = run_python_tests()
    delivery = None
    if args.delivery_evidence:
        delivery = json.loads(args.delivery_evidence.read_text(encoding="utf-8"))
    report = build_report(
        source_sha=source_sha,
        python_tests=tests,
        ticket=ticket_trial_report(),
        assist=clarification_assist_report(),
        delivery=delivery,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output_dir / "report.md").write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("schema", "sourceSha", "status", "evidenceHash")}, ensure_ascii=False))
    return 0 if report["status"] != "blocked" else 1


if __name__ == "__main__":
    raise SystemExit(main())
