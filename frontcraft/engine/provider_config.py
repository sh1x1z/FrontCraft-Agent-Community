"""Bounded model-provider presets for server-side API configuration.

The workbench may select a supported provider, but it must not accept an
arbitrary URL or persist an API key. Provider-specific credentials remain in
the server process environment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from os import environ
from typing import Mapping


_BAILIAN_REGIONS = {
    "cn-beijing": "cn-beijing",
    "us-east-1": "us-east-1",
    "ap-southeast-1": "ap-southeast-1",
    "eu-central-1": "eu-central-1",
    "ap-northeast-1": "ap-northeast-1",
    "cn-hongkong": "cn-hongkong",
}
_SAFE_WORKSPACE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class ProviderConfig:
    """A complete, non-secret configuration for one supported provider."""

    provider: str
    model: str
    base_url: str
    protocol: str
    request_path: str
    api_key_env: str
    region: str | None = None


def _required(values: Mapping[str, str], name: str) -> str:
    value = values.get(name, "").strip()
    if not value:
        raise ValueError(f"缺少环境变量 {name}")
    return value


def _bailian_config(values: Mapping[str, str]) -> ProviderConfig:
    workspace_id = _required(values, "DASHSCOPE_WORKSPACE_ID")
    if not _SAFE_WORKSPACE_ID.fullmatch(workspace_id):
        raise ValueError("DASHSCOPE_WORKSPACE_ID 格式无效")
    region = values.get("DASHSCOPE_REGION", "cn-beijing").strip()
    region_host = _BAILIAN_REGIONS.get(region)
    if region_host is None:
        raise ValueError("DASHSCOPE_REGION 不在供应商预设范围内")
    model = _required(values, "DASHSCOPE_MODEL")
    return ProviderConfig(
        provider="bailian",
        model=model,
        base_url=f"https://{workspace_id}.{region_host}.maas.aliyuncs.com/compatible-mode/v1",
        protocol="chat_completions",
        request_path="/chat/completions",
        api_key_env="DASHSCOPE_API_KEY",
        region=region,
    )


def load_provider_config(values: Mapping[str, str] | None = None) -> ProviderConfig:
    """Load one of the fixed provider presets without reading any secret value."""

    if values is None:
        values = environ
    if values.get("FRONTCRAFT_BASE_URL", "").strip():
        raise ValueError("不支持自定义地址，只能使用供应商预设")
    provider = values.get("FRONTCRAFT_PROVIDER", "deepseek").strip().lower()
    if provider == "deepseek":
        return ProviderConfig(
            provider="deepseek",
            model=values.get("FRONTCRAFT_MODEL", "deepseek-flash").strip() or "deepseek-flash",
            base_url="https://api.deepseek.com",
            protocol="responses",
            request_path="/responses",
            api_key_env="DEEPSEEK_API_KEY",
        )
    if provider == "bailian":
        return _bailian_config(values)
    raise ValueError("供应商仅支持 deepseek 或 bailian")
