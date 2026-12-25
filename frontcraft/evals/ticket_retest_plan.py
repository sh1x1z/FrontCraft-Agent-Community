"""Print the reviewed R09 sequence without accessing keys, accounts or live storage."""

import hashlib
import json
import sys

from engine.provider_config import load_provider_config
from engine.provider_transport import provider_request_body
from engine.ticket_live_policy import TicketBudget, TICKET_LIVE_MAX_BUDGET
from evals.ticket_trial_manifest import digest, manifest


def retest_plan():
    config = load_provider_config({"FRONTCRAFT_PROVIDER": "deepseek"})
    turns = []
    for ordinal, item in enumerate(manifest(live_revision=True), 24):
        payload = item["payload"]
        body = provider_request_body(payload, config)
        if len(body) != item["bytes"] or hashlib.sha256(body).hexdigest() != item["requestSha256"]:
            raise ValueError("Transport bytes differ from the reviewed manifest")
        slot = TicketBudget("full", ordinal, TICKET_LIVE_MAX_BUDGET)
        turns.append({"ordinal": slot.ordinal, "key": item["key"],
                      "instruction": json.loads(payload["input"])["instruction"],
                      "baseSha256": item["baseSha256"], "bytes": len(body),
                      "bodySha256": item["requestSha256"], "maxOutputTokens": payload["max_output_tokens"],
                      "holdMicroCny": slot.reserve})
    return {"provider": config.provider, "model": config.model, "protocol": config.protocol,
            "target": config.base_url + config.request_path, "retries": 0, "realCallAllowed": False,
            "turns": turns, "sequenceSha256": digest(turns)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(retest_plan(), ensure_ascii=False, indent=2))
