"""Preview T14 requests or check the local DeepSeek configuration, without network access."""

import argparse
import json
import os
from collections.abc import Callable
from threading import Lock

from engine.responses_adapter import build_request


def load_deepseek_api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise ValueError("未配置 DEEPSEEK_API_KEY")
    return key


def trial_requests(model: str) -> tuple[dict, dict]:
    return (
        build_request(model, "design", "我需要逐条核对文档详情，切换文档时希望列表一直可见。",
                      {"operations": ["listDocuments", "getDocument"]}),
        build_request(model, "edit", "请把文档解析失败的原因标得更醒目，保留当前筛选和选中项。",
                      {"layout": "split"}),
    )


class ReviewedTrial:
    """Allow one ordered pass over the preview, stopping on transport errors."""

    def __init__(self, model: str, send: Callable[[dict], dict]):
        self._pending = trial_requests(model)
        self._send = send
        self._lock = Lock()

    def __call__(self, payload: dict) -> dict:
        with self._lock:
            if not self._pending:
                raise ValueError("试验已结束或正在等待响应")
            expected, *remaining = self._pending
            if json.dumps(payload, sort_keys=True) != json.dumps(expected, sort_keys=True):
                raise ValueError("请求与本轮预览的内容或顺序不符")
            # Block concurrent calls and leave the trial closed if the transport raises.
            self._pending = ()
        reply = self._send(expected)
        with self._lock:
            self._pending = tuple(remaining)
        return reply


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="本地检查 T14 配置或预览请求，不联网")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--model", help="仅预览该模型的请求，不读取密钥")
    mode.add_argument("--check-key", action="store_true", help="仅检查 DEEPSEEK_API_KEY 是否已配置")
    args = parser.parse_args()
    if args.check_key:
        try:
            load_deepseek_api_key()
        except ValueError as error:
            parser.error(str(error))
        print("已配置 DEEPSEEK_API_KEY（未联网验证）")
    else:
        print(json.dumps(trial_requests(args.model), ensure_ascii=False, indent=2))
