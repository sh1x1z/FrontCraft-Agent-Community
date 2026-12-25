"""Bounded transport adapters for the fixed model-provider presets."""

from __future__ import annotations

import json
from http.client import HTTPSConnection, HTTPException
from urllib.parse import urlsplit

from engine.deepseek import MAX_REQUEST_BYTES, request_body
from engine.provider_config import ProviderConfig


MAX_RESPONSE_BYTES = 64 * 1024
MAX_OUTPUT_TOKENS = 256


def _chat_payload(payload: dict) -> dict:
    tools = []
    for tool in payload.get("tools", []):
        if not isinstance(tool, dict) or tool.get("type") != "function":
            raise ValueError("百炼工具定义不符合固定格式")
        tools.append({
            "type": "function",
            "function": {
                "name": tool.get("name"),
                "description": tool.get("description"),
                "parameters": tool.get("parameters"),
                "strict": tool.get("strict", True),
            },
        })
    wire = {
        "model": payload.get("model"),
        "messages": [
            {"role": "system", "content": payload.get("instructions", "")},
            {"role": "user", "content": payload.get("input", "")},
        ],
        "tools": tools,
        "tool_choice": payload.get("tool_choice"),
        "parallel_tool_calls": payload.get("parallel_tool_calls", False),
        "max_tokens": payload.get("max_output_tokens"),
    }
    if wire["model"] in ("qwen-plus", "qwen4-max") and any(
            tool["function"]["name"] == "decide_ticket_page_spec" for tool in tools):
        # Qwen does not support required. Keep the one-call check on the response.
        wire.update(enable_thinking=False, tool_choice="auto")
    return wire


def _normalize_chat_reply(reply: dict) -> dict:
    usage = reply.get("usage")
    choices = reply.get("choices")
    if (not isinstance(usage, dict) or not isinstance(choices, list) or len(choices) != 1
            or type(usage.get("prompt_tokens")) is not int or usage["prompt_tokens"] < 0
            or type(usage.get("completion_tokens")) is not int or usage["completion_tokens"] < 0):
        raise RuntimeError("百炼响应格式错误，结果未知")
    message = choices[0].get("message")
    calls = message.get("tool_calls") if isinstance(message, dict) else None
    if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict):
        raise RuntimeError("百炼响应缺少唯一工具调用，结果未知")
    function = calls[0].get("function")
    if (not isinstance(function, dict) or not isinstance(function.get("name"), str)
            or not isinstance(function.get("arguments"), str)):
        raise RuntimeError("百炼工具调用格式错误，结果未知")
    return {
        "status": "completed",
        "usage": {
            "input_tokens": usage["prompt_tokens"],
            "output_tokens": usage["completion_tokens"],
        },
        "output": [{
            "type": "function_call",
            "name": function["name"],
            "arguments": function["arguments"],
        }],
    }


def provider_request_body(payload: dict, config: ProviderConfig) -> bytes:
    """Serialize the same provider-specific body for terminal review and dispatch."""
    wire_payload = payload if config.protocol == "responses" else _chat_payload(payload)
    body = request_body(wire_payload)
    if len(body) > MAX_REQUEST_BYTES:
        raise ValueError("模型请求体超过本地限制，未发送")
    return body


def send_once(key: str, payload: dict, config: ProviderConfig,
              connection_factory=HTTPSConnection) -> dict:
    """Send one request to a fixed provider and normalize its tool response."""

    if not key.strip():
        raise ValueError(f"未配置 {config.api_key_env}")
    if payload.get("model") != config.model:
        raise ValueError("请求模型与供应商预设不匹配，未发送")
    max_output_tokens = payload.get("max_output_tokens")
    if type(max_output_tokens) is not int or not 1 <= max_output_tokens <= MAX_OUTPUT_TOKENS:
        raise ValueError("模型输出上限不在本地允许范围内，未发送")
    body = provider_request_body(payload, config)
    parsed = urlsplit(config.base_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("供应商预设地址无效")
    base_path = parsed.path.rstrip("/")
    request_path = f"{base_path}{config.request_path}"
    connection = connection_factory(parsed.hostname, timeout=30)
    try:
        connection.request("POST", request_path, body=body,
                           headers={"Authorization": f"Bearer {key}",
                                    "Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{config.provider} 返回 HTTP {response.status}，未继续试验")
        response_body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(response_body) > MAX_RESPONSE_BYTES:
            raise RuntimeError("模型响应超出读取限制，结果未知")
        try:
            reply = json.loads(response_body)
        except (ValueError, UnicodeError):
            raise RuntimeError("模型响应无法解析，结果未知") from None
        if not isinstance(reply, dict):
            raise RuntimeError("模型响应格式错误，结果未知")
        return reply if config.protocol == "responses" else _normalize_chat_reply(reply)
    except (OSError, HTTPException):
        raise RuntimeError("模型请求结果未知，请核对用量，不自动重试") from None
    finally:
        connection.close()
