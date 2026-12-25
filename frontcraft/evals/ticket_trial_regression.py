"""Compare two offline ticket evaluation metric snapshots."""

import json
from typing import Any


_METRICS = (
    "successRate", "clarificationRate", "rejectionRate",
    "unsafeAcceptanceRate", "failureRate", "notRunRate",
)


def compare_metric_reports(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(baseline, dict) or not isinstance(current, dict):
        raise ValueError("评测报告必须是对象")
    before = baseline.get("metrics")
    after = current.get("metrics")
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("评测报告缺少 metrics")
    if set(before) != set(_METRICS) or set(after) != set(_METRICS):
        raise ValueError("评测指标集合不完整")
    deltas = {}
    regressions = []
    for metric in _METRICS:
        old = before[metric]
        new = after[metric]
        if not isinstance(old, (int, float)) or not isinstance(new, (int, float)):
            raise ValueError("评测指标必须是数值")
        delta = round(new - old, 4)
        deltas[metric] = delta
        # Lower unsafe/failure/not-run rates are improvements.
        worsening = delta > 0 if metric in {
            "unsafeAcceptanceRate", "failureRate", "notRunRate"
        } else delta < 0
        if worsening:
            regressions.append(metric)
    return {
        "schema": "ticket-trial-regression-v1",
        "baselineSuite": baseline.get("suite"),
        "currentSuite": current.get("suite"),
        "deltas": deltas,
        "regressions": regressions,
        "passed": not regressions,
    }


def render_regression_report(report: dict[str, Any]) -> str:
    if not isinstance(report, dict) or report.get("schema") != "ticket-trial-regression-v1":
        raise ValueError("回归报告格式无效")
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
