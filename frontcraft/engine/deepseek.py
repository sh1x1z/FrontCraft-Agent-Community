"""One bounded HTTPS request, without redirects or retries."""

import json
from http.client import HTTPSConnection, HTTPException

MAX_REQUEST_BYTES = 64 * 1024


def request_body(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def send_once(key: str, payload: dict, connection_factory=HTTPSConnection) -> dict:
    body = request_body(payload)
    if len(body) > MAX_REQUEST_BYTES:
        raise ValueError("DeepSeek 请求体超过本地限制，未发送")
    connection = connection_factory("api.deepseek.com", timeout=30)
    try:
        connection.request("POST", "/responses", body=body,
                           headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"DeepSeek 返回 HTTP {response.status}，未继续试验")
        body = response.read(65537)
        if len(body) > 65536:
            raise RuntimeError("DeepSeek 响应超出读取限制，结果未知")
        try:
            reply = json.loads(body)
        except (ValueError, UnicodeError):
            raise RuntimeError("DeepSeek 响应无法解析，结果未知") from None
        if not isinstance(reply, dict):
            raise RuntimeError("DeepSeek 响应格式错误，结果未知")
        return reply
    except (OSError, HTTPException):
        raise RuntimeError("DeepSeek 请求结果未知，请核对用量，不自动重试") from None
    finally:
        connection.close()
