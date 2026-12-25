"""Run the local task API when explicitly requested."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path

from engine.live_policy import RESERVE
from engine.provider_config import ProviderConfig, load_provider_config
from engine.provider_transport import provider_request_body, send_once
from engine.ticket_live_policy import TICKET_LIVE_RESERVE, TicketBudget, ticket_preflight_estimate
from .server import create_server


def _terminal_request(payload, provider):
    body = provider_request_body(payload, provider)
    digest = hashlib.sha256(body).hexdigest()
    return digest, json.dumps(json.loads(body), ensure_ascii=False, indent=2)


def confirm_terminal(payload, binding, row, policy, provider: ProviderConfig | None = None):
    provider = provider or ProviderConfig(
        provider="deepseek", model="deepseek-flash", base_url="https://api.deepseek.com",
        protocol="responses", request_path="/responses", api_key_env="DEEPSEEK_API_KEY",
    )
    code = secrets.token_hex(3)
    stage = "布局推荐" if binding[0] == "design" else "B 分栏修改"
    digest, preview = _terminal_request(payload, provider)
    # Never print a browser-supplied request key or arbitrary contract contents.
    target = binding[1] if binding[0] == "design" else f"{binding[1]} / {binding[2]}"
    print(f"\n{provider.provider} 付费验收 · {stage} · {policy.calls + 1} / {policy.max_calls}\n"
          f"项目 {row['project_id']} · 目标 {target} · 审批 {row['id']}\n"
          f"估算已用 ¥{policy.spent / 1e6:.6f}，本次预留 ¥{RESERVE / 1e6:.6f}，预算 ¥{policy.budget / 1e6:.2f}\n"
          f"POST {provider.base_url}{provider.request_path} · 模型 {provider.model} · SHA-256 {digest}\n"
          f"{preview}", flush=True)
    try:
        answer = input(f"仅本次发送请输入 {code}，其他输入取消（预览后 5 分钟内有效）：")
    except (EOFError, OSError):
        return False
    return answer == code and time.time() < row["expires"]


def confirm_ticket_terminal(payload, approval, row, provider: ProviderConfig, *, budget=None, expected=None):
    code = secrets.token_hex(3)
    digest, preview = _terminal_request(payload, provider)
    reserve = budget.reserve if budget else TICKET_LIVE_RESERVE
    warning = "未核实单次强制费用上限请取消；累计额度或余额预警不等于单次上限。"
    if budget is not None:
        if digest != expected:
            print("组合预算请求摘要不符，未发送。", flush=True)
            return False
        warning = (f"组合预算 {budget.stage} · 累计第 {budget.ordinal} 笔 · 本次估值 ¥{budget.estimate / 1e6:.6f}。"
                   "本地估值非硬上限，当前请求仍可能超额。未核实价格、累计拒绝规则或单次授权请取消。")
    print(f"\n{provider.provider} 工单真实调用 · {approval['calls'] + 1} / {approval['maxCalls']}\n"
          f"任务 {approval['runId']} · 审批 {approval['id']}\n"
          f"POST {provider.base_url}{provider.request_path}\n"
          f"模型 {provider.model} · 协议 {provider.protocol} · 请求 SHA-256 {digest}\n"
          f"{warning}\n"
          f"估算已用 ¥{approval['spentMicroCny'] / 1e6:.6f}，本次预留 ¥{reserve / 1e6:.6f}，"
          f"审批预算 ¥{approval['budgetMicroCny'] / 1e6:.6f}（非供应商硬上限）\n"
          f"外发范围 {', '.join(approval['scope'])}\n{preview}", flush=True)
    try:
        answer = input(f"仅本次发送请输入 {code}，其他输入取消（预览后 5 分钟内有效）：")
    except (EOFError, OSError):
        return False
    return answer == code and time.time() < row["expires_at"]


def main() -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Run the local FrontCraft task API")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--workbench", action="store_true", help="Serve the built workbench on the API port")
    parser.add_argument("--live", action="store_true", help="Enable the two-request workbench acceptance")
    parser.add_argument("--ticket-live", action="store_true", help="Enable explicitly opted-in ticket model transport")
    parser.add_argument("--build-cache", type=Path, help="Enable offline Docker builds using this npm cache")
    parser.add_argument("--browser-cache", type=Path, help="Offline host npm cache for browser checks")
    parser.add_argument("--browser-evidence", type=Path, help="Local browser screenshot directory")
    parser.add_argument("--playwright-path", type=Path, help="Existing local Playwright package directory")
    parser.add_argument("--ticket-combo", nargs=4, metavar=("STAGE", "ORDINAL", "MICRO_CNY", "SHA256"),
                        help="Pin a separately approved ticket request to a cumulative budget slot")
    args = parser.parse_args()
    budget = expected = None
    if args.ticket_combo:
        if not args.ticket_live:
            parser.error("组合预算仅用于 --ticket-live")
        stage, ordinal, estimate, expected = args.ticket_combo
        if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            parser.error("组合预算需要精确请求摘要")
        try:
            budget = TicketBudget(stage, int(ordinal), int(estimate))
        except ValueError:
            parser.error("组合预算阶段、累计序号或单次估值无效")
    options = {}
    if args.build_cache is not None:
        if args.host != "127.0.0.1" or args.live or args.ticket_live:
            parser.error("隔离构建仅允许本机 127.0.0.1，不能与真实验收同时启用")
        options["build_cache"] = args.build_cache
    browser_options = {name: getattr(args, name) for name in ("browser_cache", "browser_evidence", "playwright_path")}
    if any(value is not None for value in browser_options.values()):
        if any(value is None for value in browser_options.values()):
            parser.error("浏览器检查需同时提供 --browser-cache、--browser-evidence 和 --playwright-path")
        if args.host != "127.0.0.1" or args.live or args.ticket_live:
            parser.error("浏览器检查仅允许本机 127.0.0.1，不能与真实验收同时启用")
        options.update(browser_options)
    if args.live and args.ticket_live:
        parser.error("设计工作台真实验收与工单真实调用不能同时启用")
    if args.live:
        if args.host != "127.0.0.1" or not args.workbench:
            parser.error("真实验收仅允许 127.0.0.1 和 --workbench")
        if not sys.stdin or not sys.stdout or not sys.stdin.isatty() or not sys.stdout.isatty():
            parser.error("真实验收需要交互终端")
        local = os.environ.get("LOCALAPPDATA")
        if not local or args.db.resolve() != (Path(local) / "FrontCraft/runtime.sqlite3").resolve():
            parser.error(r"真实验收仅允许 %LOCALAPPDATA%\FrontCraft\runtime.sqlite3")
        try:
            provider = load_provider_config()
        except ValueError as error:
            parser.error(str(error))
        key = os.environ.get(provider.api_key_env, "").strip()
        if not key:
            parser.error(f"未配置 {provider.api_key_env}")
        options = {
            "live_send": lambda payload: send_once(key, payload, provider),
            "terminal_confirm": lambda payload, binding, row, policy: confirm_terminal(
                payload, binding, row, policy, provider),
        }
    elif args.ticket_live:
        if args.host != "127.0.0.1" or not args.workbench:
            parser.error("工单真实调用仅允许 127.0.0.1 和 --workbench")
        if not sys.stdin or not sys.stdout or not sys.stdin.isatty() or not sys.stdout.isatty():
            parser.error("工单真实调用需要交互终端")
        local = os.environ.get("LOCALAPPDATA")
        if not local or args.db.resolve() != (Path(local) / "FrontCraft/runtime.sqlite3").resolve():
            parser.error(r"工单真实调用仅允许 %LOCALAPPDATA%\FrontCraft\runtime.sqlite3")
        try:
            provider = load_provider_config()
            reserve = budget.reserve if budget else TICKET_LIVE_RESERVE
            estimate = ticket_preflight_estimate(provider, reserve)
        except ValueError as error:
            parser.error(str(error))
        if estimate > reserve:
            parser.error(f"工单估值 ¥{estimate / 1e6:.6f} 超过本次预留 ¥{reserve / 1e6:.6f}，未启动")
        key = os.environ.get(provider.api_key_env, "").strip()
        if not key:
            parser.error(f"未配置 {provider.api_key_env}")
        options = {
            "ticket_budget": budget,
            "ticket_live_send": lambda payload: send_once(key, payload, provider),
            "ticket_live_provider": provider.provider,
            "ticket_live_model": provider.model,
            "ticket_live_confirm": lambda payload, approval, row: confirm_ticket_terminal(
                payload, approval, row, provider, budget=budget, expected=expected),
        }
    web_root = Path(__file__).resolve().parents[1] / "workbench" / "dist" if args.workbench else None
    if web_root and not (web_root / "index.html").is_file():
        parser.error("Build the workbench first: npm --prefix apps/workbench run build")
    server = create_server(args.db, host=args.host, port=args.port, web_root=web_root, **options)
    try:
        print(f"FrontCraft API listening on http://{args.host}:{args.port}", flush=True)
        server.serve_forever()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
