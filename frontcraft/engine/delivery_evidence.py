"""Stable, privacy-preserving delivery evidence summaries."""

from copy import deepcopy
import hashlib
import json
from typing import Any


_RESULTS = {"passed", "failed", "blocked", "not_run"}
_SAFE_STAGE_KEYS = ("result", "stage", "projectHash", "evidenceId", "browserVersion")


def _stage(value: dict[str, Any] | None, default_stage: str) -> dict[str, Any]:
    if value is None:
        return {"result": "not_run", "stage": default_stage}
    if not isinstance(value, dict) or value.get("result") not in _RESULTS:
        raise ValueError("交付阶段证据状态无效")
    safe = {"result": value["result"], "stage": value.get("stage", default_stage)}
    if not isinstance(safe["stage"], str) or not safe["stage"]:
        raise ValueError("交付阶段证据缺少阶段名称")
    for key in _SAFE_STAGE_KEYS[2:]:
        candidate = value.get(key)
        if candidate is not None:
            if not isinstance(candidate, str) or len(candidate) > 256:
                raise ValueError("交付阶段证据字段无效")
            safe[key] = candidate
    return safe


def summarize_delivery_evidence(
    *, version_id: str, source_hash: str, suite_version: str,
    build: dict[str, Any] | None, browser: dict[str, Any] | None,
    export: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return only bounded identity/stage data and a digest of that summary."""
    for name, value in (("version_id", version_id), ("source_hash", source_hash),
                        ("suite_version", suite_version)):
        if not isinstance(value, str) or not value:
            raise ValueError(f"{name} 无效")
    stages = {
        "build": _stage(build, "build"),
        "browser": _stage(browser, "browser"),
        "export": _stage(export, "export"),
    }
    results = [stage["result"] for stage in stages.values()]
    overall = "passed" if all(result == "passed" for result in results) else (
        "failed" if "failed" in results else "blocked" if "blocked" in results else "not_run"
    )
    summary = {
        "schema": "ticket-delivery-evidence-v1",
        "versionId": version_id,
        "sourceHash": source_hash,
        "suiteVersion": suite_version,
        "overall": overall,
        "stages": stages,
    }
    digest = hashlib.sha256(json.dumps(
        summary, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()
    return {**deepcopy(summary), "evidenceHash": digest}
