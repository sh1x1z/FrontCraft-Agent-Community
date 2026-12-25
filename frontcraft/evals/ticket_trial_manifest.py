"""Print deterministic public ticket requests only. No transport or holdout access."""

import hashlib
import json
from pathlib import Path

from engine.deepseek import MAX_REQUEST_BYTES, request_body
from engine.live_policy import MODEL
from engine.natural_language_spec import ticket_observation
from engine.responses_adapter import build_live_ticket_request, build_request
from engine.trusted_ticket import ticket_spec


def public_cases():
    return json.loads(Path(__file__).with_name("ticket_trial_cases.json").read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(request_body(value)).hexdigest()


def manifest(*, live_revision=False):
    """Reconstruct the original bytes by default; the live revision is still offline."""
    rows = []
    for case in public_cases():
        base = ticket_spec()
        for index, turn in enumerate(case["turns"], 1):
            instruction = turn["requirement"]
            if live_revision:
                observation = ticket_observation(base, instruction, include_existing_display=False)
                payload = build_live_ticket_request(MODEL, instruction, observation)
            else:
                payload = build_request(MODEL, "ticket_page_spec", instruction, ticket_observation(base))
            size = len(request_body(payload))
            if size > MAX_REQUEST_BYTES:
                raise ValueError("试验请求过大")
            rows.append({"key": f"{case['id']}.{index}", "baseSha256": digest(base),
                         "requestSha256": digest(payload), "bytes": size, "payload": payload})
            # Only the next fixture sees the preceding reference state.
            if turn["status"] == "ready":
                base["page"].update(turn["patch"])
    return rows


if __name__ == "__main__":
    print(json.dumps(manifest(), ensure_ascii=False, indent=2))
