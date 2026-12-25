"""Run a bounded, offline repair drill over trusted document fixtures."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from typing import Any, Callable

from generator import document_spec


FIXTURES = {"long-name-overflow", "unrepairable-overflow"}


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _revision_id() -> str:
    return f"repair-revision-{uuid.uuid4().hex[:12]}"


class RepairExercise:
    """Apply only the predefined fixture repair, never arbitrary model or code edits."""

    def __init__(self, build_runner: Callable[..., dict[str, Any]], browser_runner: Callable[..., dict[str, Any]], *,
                 max_attempts: int = 3):
        if type(max_attempts) is not int or max_attempts < 1 or max_attempts > 3:
            raise ValueError("修复次数必须在 1 到 3 次之间")
        self.build_runner = build_runner
        self.browser_runner = browser_runner
        self.max_attempts = max_attempts

    @staticmethod
    def _validate_spec(spec: dict[str, Any]) -> None:
        if not isinstance(spec, dict):
            raise ValueError("PageSpec 必须是对象")
        if spec.get("layout") != "split":
            raise ValueError("仅支持固定 B 文档样例")
        expected = document_spec("split")
        if spec != expected:
            raise ValueError("仅支持固定 B 文档样例")

    @staticmethod
    def _failure_signature(report: dict[str, Any]) -> str:
        return _hash({key: report.get(key) for key in ("result", "stage", "step", "summary", "viewports")})

    @staticmethod
    def _revision(spec: dict[str, Any], parent_id: str | None, attempt: int, patch: str | None) -> dict[str, Any]:
        return {"id": _revision_id(), "parentId": parent_id, "attempt": attempt,
                "sourceHash": _hash(spec), "spec": copy.deepcopy(spec), "patch": patch}

    def run(self, spec: dict[str, Any], fixture: str) -> dict[str, Any]:
        self._validate_spec(spec)
        if fixture not in FIXTURES:
            raise ValueError("不支持的固定故障夹具")

        current = copy.deepcopy(spec)
        revisions: list[dict[str, Any]] = []
        previous_failure: str | None = None
        attempts = 0
        parent_id = None
        patch = "注入固定长文件名布局故障" if fixture == "long-name-overflow" else "注入不可修复固定溢出故障"

        for attempt in range(self.max_attempts + 1):
            revision = self._revision(current, parent_id, attempt, patch)
            build = self.build_runner(revision["spec"])
            revision["build"] = build
            revisions.append(revision)
            if build.get("result") == "blocked":
                return {"status": "blocked", "attempts": attempts, "stopReason": "build_blocked", "revisions": revisions}
            if build.get("result") != "passed":
                return {"status": "stopped", "attempts": attempts, "stopReason": "build_failed", "revisions": revisions}

            browser = self.browser_runner(revision["spec"], build_project_hash=build.get("projectHash"),
                                         fixture=fixture, attempt=attempt)
            revision["browser"] = browser
            if browser.get("result") == "passed":
                return {"status": "passed", "attempts": attempts, "stopReason": None, "revisions": revisions}
            if browser.get("result") == "blocked":
                return {"status": "blocked", "attempts": attempts, "stopReason": "browser_blocked", "revisions": revisions}
            if browser.get("result") != "failed":
                return {"status": "stopped", "attempts": attempts, "stopReason": "invalid_browser_result", "revisions": revisions}

            if browser.get("step") != "viewport_390" or not any(
                isinstance(sample, dict) and sample.get("width") == 390 and sample.get("overflow", 0) > 0
                for sample in browser.get("viewports", [])
            ):
                return {"status": "stopped", "attempts": attempts, "stopReason": "unexpected_failure",
                        "revisions": revisions}

            failure = self._failure_signature(browser)
            if attempt >= self.max_attempts:
                return {"status": "stopped", "attempts": attempts, "stopReason": "max_attempts", "revisions": revisions}
            if failure == previous_failure:
                return {"status": "stopped", "attempts": attempts, "stopReason": "repeated_failure", "revisions": revisions}
            previous_failure = failure

            parent_id = revision["id"]
            attempts += 1
            if fixture == "long-name-overflow":
                current = copy.deepcopy(spec)
                patch = "移除固定故障注入样式；保留原规格并重跑完整浏览器回归"
            else:
                # The intentionally unrepairable fixture has no permitted patch.
                current = copy.deepcopy(current)
                patch = "未应用修复：固定故障样例不可修复"

        raise AssertionError("修复循环未返回结果")
