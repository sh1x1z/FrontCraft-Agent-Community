"""Report the bounded clarification-assist scenarios separately from public model trials."""

from __future__ import annotations

import json
from pathlib import Path


CASES = Path(__file__).with_name("ticket_clarification_assist_cases.json")


def report() -> dict:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    actions = {case["action"] for case in cases}
    return {
        "suite": "ticket-clarification-assist-v1",
        "boundary": {
            "modelPrediction": False,
            "manualFieldSelection": True,
            "manualCopyEntry": True,
            "includedInPublicTrialDenominator": False,
            "realModelCalls": 0,
        },
        "scenarios": {
            "total": len(cases),
            "fillDraft": sum(case["action"] == "fill" for case in cases),
            "cancel": sum(case["action"] == "cancel" for case in cases),
            "retype": sum(case["action"] == "retype" for case in cases),
            "switchTask": sum(case["action"] == "switch_task" for case in cases),
            "singleCandidate": sum(len(case.get("candidateFields", [])) == 1 for case in cases),
            "multiCandidate": sum(len(case.get("candidateFields", [])) > 1 for case in cases),
            "actions": sorted(actions),
        },
        "caseIds": [case["id"] for case in cases],
        "caseDetails": [
            {key: case[key] for key in ("id", "reference", "opening", "candidateFields", "action", "field", "value", "draft", "retyped") if key in case}
            for case in cases
        ],
        "browserEvidence": {
            "command": "node frontcraft/tests/external_contract_browser.cjs",
            "covered": [
                "field selection is initially empty",
                "fill draft makes no POST and no version",
                "cancel clears the assistant",
                "retype, mode switch, reload and version restore clear assistant state",
                "rejected proposal hides the assistant",
            ],
        },
    }


def main() -> int:
    print(json.dumps(report(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
