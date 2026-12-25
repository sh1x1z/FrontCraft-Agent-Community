"""Summarize supplied offline evaluation results without running an evaluation."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


_SCENARIOS = Path(__file__).with_name("scenarios.json")
EXTENDED_MANIFEST = Path(__file__).with_name("extended-scenarios.json")
_SOURCES = ("fixture", "fault_injection")
_STRATEGIES = ("A", "B", "C")
_STAGES = ("firstBuild", "finalBuild", "firstTask", "finalTask")
_CONCLUDED = ("passed", "failed")
_STATES = (*_CONCLUDED, "blocked", "not_run")
_FIELDS = {"source", "strategy", "caseId", "repeat", "repairAttempted", *_STAGES}


def _rate(passed: int, denominator: int) -> dict[str, int | float | None]:
    return {"passed": passed, "denominator": denominator, "rate": passed / denominator if denominator else None}


def _summarize_group(records: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {"runs": len(records)}
    for stage in _STAGES:
        counts = Counter(record[stage] for record in records)
        summary[stage] = {**{state: counts[state] for state in _STATES},
                          **_rate(counts["passed"], counts["passed"] + counts["failed"])}

    eligible = [record for record in records
                if (record["firstBuild"] == "failed" or record["firstTask"] == "failed")
                and record["finalBuild"] in _CONCLUDED and record["finalTask"] in _CONCLUDED]
    repaired = sum(record["repairAttempted"] and record["finalBuild"] == record["finalTask"] == "passed"
                   for record in eligible)
    summary["repair"] = _rate(repaired, len(eligible))
    return summary


def summarize(records: object, scenario_ids: set[str]) -> dict[str, dict[str, dict[str, Any]]]:
    """Validate the whole report before returning independent source/strategy groups."""
    if not isinstance(records, list):
        raise ValueError("report must be a JSON array")

    identities: set[tuple[str, str, str, int]] = set()
    groups: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for index, record in enumerate(records, start=1):
        location = f"record {index}"
        if not isinstance(record, dict) or record.keys() != _FIELDS:
            raise ValueError(f"{location}: expected exactly these fields: {', '.join(sorted(_FIELDS))}")
        source, strategy, case_id, repeat = (record[key] for key in ("source", "strategy", "caseId", "repeat"))
        if source not in _SOURCES:
            raise ValueError(f"{location}: source must be fixture or fault_injection")
        if strategy not in _STRATEGIES:
            raise ValueError(f"{location}: strategy must be A, B, or C")
        if not isinstance(case_id, str) or case_id not in scenario_ids:
            raise ValueError(f"{location}: caseId must name a scenario in the fixed manifest")
        if type(repeat) is not int or repeat < 1:
            raise ValueError(f"{location}: repeat must be a positive integer")
        if not isinstance(record["repairAttempted"], bool):
            raise ValueError(f"{location}: repairAttempted must be a boolean")
        for stage in _STAGES:
            if record[stage] not in _STATES:
                raise ValueError(f"{location}: {stage} must be one of {', '.join(_STATES)}")

        identity = (source, strategy, case_id, repeat)
        if identity in identities:
            raise ValueError(f"{location}: duplicate source, strategy, caseId, and repeat")
        identities.add(identity)
        groups.setdefault(source, {}).setdefault(strategy, []).append(record)

    return {source: {strategy: _summarize_group(group) for strategy, group in strategies.items()}
            for source, strategies in groups.items()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="local UTF-8 JSON array of offline results")
    parser.add_argument("--suite", choices=("extended",), help="validate against the extended suite manifest")
    args = parser.parse_args()
    try:
        manifest = EXTENDED_MANIFEST if args.suite == "extended" else _SCENARIOS
        scenarios = json.loads(manifest.read_text(encoding="utf-8"))
        records = json.loads(args.input.read_text(encoding="utf-8"))
        summary = summarize(records, {scenario["id"] for scenario in scenarios})
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
