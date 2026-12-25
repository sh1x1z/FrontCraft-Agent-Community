"""Bind bounded synthetic fixture bytes to one public trial turn, never to a provider."""

import json
from pathlib import Path

from engine.deepseek import request_body
from engine.live_policy import INPUT_LIMIT, MODEL, OUTPUT_LIMIT
from engine.natural_language_spec import ticket_proposal_for_spec
from engine.responses_adapter import ResponsesAdapter
from engine.trusted_ticket import ticket_spec
from evals.ticket_trial_manifest import digest, manifest


FIXTURES = Path(__file__).with_name("ticket_trial_fixtures")


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("合成样本包含重复字段")
    return fields


def _bound_sample(raw: bytes, key: str, base: dict):
    if not isinstance(raw, bytes) or len(raw) > 65536:
        raise ValueError("合成样本必须是 64 KiB 以内的 UTF-8 字节")
    try:
        envelope = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("合成样本不是有效 JSON") from None
    fields = {"source", "key", "requestSha256", "baseSha256", "reply"}
    if not isinstance(envelope, dict) or set(envelope) != fields or envelope["source"] != "local-synthetic":
        raise ValueError("仅接受本地合成响应样本")
    row = next((row for row in manifest() if row["key"] == key), None)
    if (not row or any(envelope[field] != row[field] for field in ("key", "requestSha256", "baseSha256"))
            or digest(base) != row["baseSha256"]):
        raise ValueError("样本与公开请求或当前基准不一致")
    reply = envelope["reply"]
    if not isinstance(reply, dict) or set(reply) != {"status", "usage", "output"}:
        raise ValueError("合成响应结构错误")
    usage, output = reply["usage"], reply["output"]
    if (not isinstance(usage, dict) or set(usage) != {"input_tokens", "output_tokens"}
            or any(type(usage[k]) is not int or not 0 <= usage[k] <= maximum
                   for k, maximum in (("input_tokens", INPUT_LIMIT), ("output_tokens", OUTPUT_LIMIT)))):
        raise ValueError("合成用量无效或超过预留")
    if (not isinstance(output, list) or len(output) != 1 or not isinstance(output[0], dict)
            or set(output[0]) != {"type", "name", "arguments"}):
        raise ValueError("合成样本只允许一条工具响应")
    return row, reply


def _validated(raw: bytes, key: str, base: dict):
    row, reply = _bound_sample(raw, key, base)
    instruction = json.loads(row["payload"]["input"])["instruction"]

    def replay(payload):
        if digest(payload) != row["requestSha256"]:
            raise ValueError("重建请求不一致")
        return reply

    try:
        proposal = ticket_proposal_for_spec(instruction, base, ResponsesAdapter(MODEL, replay))
        request_body([proposal.spec, proposal.question])
    except (UnicodeError, RecursionError):
        raise ValueError("合成工具参数编码或嵌套错误") from None
    if proposal.spec == base:
        raise ValueError("合成提案没有改动")
    return proposal, reply


def import_proposal(raw: bytes, key: str, base: dict):
    return _validated(raw, key, base)[0]


def bound_reply(raw: bytes, key: str, base: dict):
    """Return only a fully validated reply for a local Responses test double."""
    return _validated(raw, key, base)[1]


def replay_fixture(payload):
    """Test-only transport. Never fall back to rules for an unrecognised payload."""
    fingerprint = digest(payload)
    for row in manifest():
        if row["key"] in ("P13.1", "P13.2") and row["requestSha256"] == fingerprint:
            base = ticket_spec()
            base["page"].update(json.loads(payload["input"])["currentCopy"])
            raw = (FIXTURES / (row["key"] + ".json")).read_bytes()
            return bound_reply(raw, row["key"], base)
    raise ValueError("没有与预览请求匹配的合成响应")
