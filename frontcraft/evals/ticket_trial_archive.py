"""Compare audited trials without sending requests or regrading missing specs."""

import json
from pathlib import Path

from evals.ticket_retest_plan import retest_plan
from evals.ticket_trial_manifest import manifest, public_cases


def read_archive(*, retest=False):
    filename = "r10_deepseek_v1.json" if retest else "g376_deepseek_v1.json"
    return json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))


def summarize(archive, references, *, retest=False):
    if (archive["suite"], archive["provider"], archive["model"], archive["protocol"]) != (
            "public-ticket-trial-v1", "deepseek", "deepseek-flash", "responses"):
        raise ValueError("Unexpected trial identity")
    turns = archive["turns"]
    if retest and archive.get("sequenceSha256") != retest_plan()["sequenceSha256"]:
        raise ValueError("Retest sequence mismatch")
    targets = [(case["id"], f"{case['id']}.{i}", step["status"])
               for case in public_cases() for i, step in enumerate(case["turns"], 1)]
    cases = {}
    counts = {}
    failures = []
    builds = 0
    first = 24 if retest else 2
    for ordinal, ((case, key, expected), row, ref) in enumerate(zip(targets, turns, references, strict=True), first):
        if (row["ordinal"], row["key"], row["hash"]) != (ordinal, key, ref["requestSha256"]) or ref["key"] != key:
            raise ValueError(f"Reference mismatch: {key}")
        actual = row["actual"]
        if retest and (row.get("scopeBlocked") is not False or
                       (expected == "ready" and row["passed"] and row.get("savedSpecExact") is not True)):
            raise ValueError(f"Unverified retest decision: {key}")
        if (actual not in ("ready", "rejected", "clarification_required", "failed")
                or type(row["passed"]) is not bool or (row["passed"] and actual != expected)):
            raise ValueError(f"Invalid grade: {key}")
        if (any(type(row[k]) is not int or row[k] < 0 for k in ("input", "output", "estimate"))
                or row["estimate"] != 2 * row["input"] + 8 * row["output"]):
            raise ValueError(f"Usage mismatch: {key}")
        cases[case] = cases.get(case, True) and row["passed"]
        group = counts.setdefault(expected, {"passed": 0, "total": 0})
        group["total"] += 1
        group["passed"] += row["passed"]
        if not row["passed"]:
            failures.append(key)
        elif expected == "ready" and row["build"] == row["browser"] == "passed":
            builds += 1
    return {"passedCases": sum(cases.values()), "cases": len(cases), "passedTurns": len(turns) - len(failures),
            "turns": len(turns), "failures": failures, "semanticPass": all(cases.values()), "byTarget": counts,
            "validDecisions": sum(r["actual"] != "failed" for r in turns), "verifiedBuildAndBrowser": builds,
            "inputTokens": sum(r["input"] for r in turns), "outputTokens": sum(r["output"] for r in turns),
            "estimateMicroCny": sum(r["estimate"] for r in turns),
            "actualBillingMicroCny": archive["actualBillingMicroCny"]}


if __name__ == "__main__":
    print(json.dumps({"G376": summarize(read_archive(), manifest()),
                      "R10": summarize(read_archive(retest=True), manifest(live_revision=True), retest=True)}, indent=2))
