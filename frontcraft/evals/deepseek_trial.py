"""One-shot T14 runner for the approved DeepSeek trial, separate from the workbench."""

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from http.client import HTTPSConnection
from pathlib import Path

from engine.contracts import parse_openapi_contract
from engine.deepseek import request_body as _body, send_once
from engine.design_agent import DesignAgent
from engine.responses_adapter import ResponsesAdapter
from evals.t14 import ReviewedTrial, load_deepseek_api_key, trial_requests
from generator.vue_generator import render_vue_page

ROOT = Path(__file__).resolve().parents[1]
MODEL = "deepseek-flash"
AUDIT_PATH = ROOT / "artifacts" / "t14-deepseek.jsonl"
BUDGET_MICRO_CNY = 50000
INPUT_TOKEN_RESERVE = 8192
PEAK_INPUT_MICRO_CNY = 2
PEAK_OUTPUT_MICRO_CNY = 8
APPROVED_HASHES = (
    "a7f9a8e1bbe4849d94590adbd755c01816ed3576f89616667302c14cf3f2dae5",
    "9ccd7c6da65b5fe63106a49ddfda91d074ab5a1d145d4cd84e97dc79d173538c",
)
INPUT_SUMMARIES = ("listDocuments, getDocument", "split · /detail/emphasizeFailure")


def _send(key: str, payload: dict) -> dict:
    return send_once(key, payload, HTTPSConnection)


def _fixtures() -> tuple[dict, dict]:
    example = ROOT / "examples" / "documents"
    document = json.loads((example / "documents.openapi.json").read_text(encoding="utf-8"))
    mapping = json.loads((example / "page-mapping.json").read_text(encoding="utf-8"))
    return parse_openapi_contract(document), mapping


def run_trial(audit_path: Path) -> None:
    requests = trial_requests(MODEL)
    if tuple(hashlib.sha256(_body(request)).hexdigest() for request in requests) != APPROVED_HASHES:
        raise ValueError("请求与已批准的请求体不一致")
    reserves = [INPUT_TOKEN_RESERVE * PEAK_INPUT_MICRO_CNY
                + request["max_output_tokens"] * PEAK_OUTPUT_MICRO_CNY for request in requests]
    if sum(reserves) > BUDGET_MICRO_CNY:
        raise ValueError("两次请求的预留费用超过试验预算")
    contract, mapping = _fixtures()
    design, edit = [json.loads(request["input"])["instruction"] for request in requests]
    key = load_deepseek_api_key()
    spent = 0
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("x", encoding="utf-8") as audit:
        def log(**fields):
            fields.update(model=MODEL, timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            audit.write(json.dumps(fields, ensure_ascii=False) + "\n")
            audit.flush()
            os.fsync(audit.fileno())

        def send(payload):
            index = len(adapter.records) - 1
            if spent + reserves[index] > BUDGET_MICRO_CNY:
                raise ValueError("剩余预算不足，未发送请求")
            log(stage=adapter.records[-1]["stage"], status="pending", inputSummary=INPUT_SUMMARIES[index],
                requestSha256=APPROVED_HASHES[index], reservedMicroCny=reserves[index])
            return _send(key, payload)

        adapter = ResponsesAdapter(MODEL, ReviewedTrial(MODEL, send))
        agent = DesignAgent(adapter)
        def step(index, run):
            nonlocal spent
            try:
                outcome, trace = run()
            except (RuntimeError, ValueError):
                if len(adapter.records) > index:
                    log(**adapter.records[-1])
                log(status="stopped")
                raise
            record = adapter.records[-1]
            cost = record["inputTokens"] * PEAK_INPUT_MICRO_CNY + record["outputTokens"] * PEAK_OUTPUT_MICRO_CNY
            spent += cost
            log(**record, peakMicroCny=cost, toolTrace=trace)
            if (record["inputTokens"] > INPUT_TOKEN_RESERVE
                    or record["outputTokens"] > requests[index]["max_output_tokens"]):
                log(status="stopped", reason="usage_outside_reserve", peakMicroCny=spent)
                raise ValueError("返回用量超出预留，不再发送请求")
            return outcome

        specs = step(0, lambda: agent.propose(design, contract, mapping))
        revised = step(1, lambda: agent.edit(edit, specs[0]))
        if (specs[0]["layout"] != "split" or revised != {
                **specs[0], "detail": {**specs[0]["detail"], "emphasizeFailure": True}}
                or ".failure-reason.emphasized" not in render_vue_page(revised)):
            log(status="stopped", reason="revision_validation")
            raise ValueError("修改未通过 B 分栏验收检查")
        log(status="passed", peakMicroCny=spent, layout="split", emphasizeFailure=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="执行已获批的一次性 T14 云端试验")
    parser.add_argument("--run", action="store_true", required=True, help="发送已获批的两条合成请求")
    parser.parse_args()
    try:
        run_trial(AUDIT_PATH)
    except FileExistsError:
        print("本轮已有记录，禁止重复发送：", AUDIT_PATH, file=sys.stderr)
        return 1
    except (RuntimeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except OSError:
        print("本地记录写入失败，未继续试验，请先检查已有用量", file=sys.stderr)
        return 1
    print("T14 已通过，记录：", AUDIT_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
