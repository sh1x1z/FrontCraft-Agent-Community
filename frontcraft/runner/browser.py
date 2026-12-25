"""Run the trusted document page through host Chrome and Playwright."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable

from generator import document_files, document_spec
from engine.page_spec import normalize_page_spec
from runner.sample_api import SampleDocumentApi


WIDTHS = (1440, 1280, 1024, 1023, 768, 390)
STEPS = {
    "loading": "T06 列表加载状态断言失败",
    "list_retry": "T06 列表 500 或筛选重试断言失败",
    "empty": "T06 空结果断言失败",
    "detail_retry": "T06 详情 404 或重试断言失败",
    "detail_race": "T06 快速切换详情断言失败",
    "failed_filter": "T04 分页或 FAILED 筛选断言失败",
    "normal_detail": "T05 正常详情断言失败",
    "name_filter": "文档名称筛选断言失败",
    "page_errors": "页面出现非预期脚本错误或外部请求",
}


def _wait_for_http(origin: str, vite: subprocess.Popen, timeout: float = 20) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and vite.poll() is None:
        try:
            with opener.open(origin, timeout=1) as response:
                if response.status == 200 and vite.poll() is None:
                    return
        except OSError:
            pass
        time.sleep(0.1)
    raise TimeoutError("Vite 服务未就绪")


def _port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class BrowserCheck:
    def __init__(self, cache: str | Path, evidence_root: str | Path, playwright_path: str | Path,
                 *, node: str | None = None, npm: str | None = None,
                 chrome: Path | None = None, checkpoints: Path | None = None,
                 run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                 launch: Callable[..., subprocess.Popen] = subprocess.Popen,
                 timeout: int = 150):
        self.cache = Path(cache).resolve()
        self.evidence_root = Path(evidence_root).resolve()
        self.playwright_path = Path(playwright_path).resolve()
        self.chrome = chrome
        self.checkpoints = checkpoints
        self.node = node or shutil.which("node") or "node"
        npm_command = "npm.cmd" if os.name == "nt" else "npm"
        self.npm = npm or shutil.which(npm_command) or npm_command
        self.run = run
        self.launch = launch
        self.timeout = timeout

    def __call__(self, spec: dict[str, Any], *, build_project_hash: str | None = None,
                 fixture: str | None = None, attempt: int = 0, api_mode: str = "mock",
                 evaluation: str | None = None) -> dict[str, Any]:
        def blocked(stage, summary):
            return {**identity, "result": "blocked", "stage": stage, "summary": summary}

        identity = {}
        if (api_mode not in {"mock", "local-sample"}
                or (api_mode == "local-sample" and (fixture is not None or spec.get("layout") != "split"))):
            return blocked("template", "浏览器 API 模式无效或仅支持 B 分栏样例")
        if (fixture not in (None, "long-name-overflow", "unrepairable-overflow")
                or type(attempt) is not int or attempt < 0 or attempt > 3
                or (fixture is None and attempt != 0)):
            return blocked("template", "故障夹具参数无效")
        try:
            if fixture is not None and spec.get("layout") != "split":
                raise ValueError("演练仅支持 B 分栏")
            expected = document_spec(spec["layout"])
            spec = normalize_page_spec(spec)
            if spec["layout"] == "split" and spec["detail"].get("emphasizeFailure") is True:
                expected["detail"]["emphasizeFailure"] = True
            if spec != expected:
                raise ValueError("非固定文档规格")
            files = document_files(spec)
        except (KeyError, OSError, ValueError):
            return blocked("template", "仅支持固定 A/B 文档样例及 B 分栏强调样式")
        identity["projectHash"] = hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if evaluation is not None and (evaluation not in ("basic-documents", "empty-list", "long-name")
                or spec["layout"] != "split" or api_mode != "mock" or fixture is not None
                or not self.checkpoints or not build_project_hash):
            return blocked("template", "离线评测仅支持已构建的固定 B 分栏场景，且需要独立证据路径")
        if build_project_hash is not None and identity["projectHash"] != build_project_hash:
            return blocked("template", "模板已变化，请重新通过构建后再执行浏览器检查")
        if not (self.playwright_path / "package.json").is_file():
            return blocked("environment", "Playwright 运行时不可用")
        if not self.cache.is_dir():
            return blocked("install", "离线 npm 缓存不存在")
        if shutil.which(self.node) is None or shutil.which(self.npm) is None:
            return blocked("environment", "Node.js 或 npm 不可用")

        stage = "install"
        sample_api = SampleDocumentApi() if api_mode == "local-sample" else None
        try:
            if sample_api is not None:
                stage = "sample_api"
                sample_api.start()
            stage = "install"
            with TemporaryDirectory(prefix="frontcraft-browser-") as folder:
                project = Path(folder)
                for name, content in files.items():
                    target = project / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8", newline="\n")
                # Use the caller's OS essentials for Chrome, not model keys, proxies or Node/npm overrides.
                keys = ("PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP", "HOME", "USERPROFILE",
                        "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "WINDIR", "LANG")
                env = {key: os.environ[key] for key in keys if key in os.environ}
                env.update(npm_config_cache=str(self.cache), npm_config_userconfig=str(project / "empty-npmrc"),
                           npm_config_globalconfig=str(project / "empty-global-npmrc"))
                npm = self.run([self.npm, "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"],
                               cwd=project, env=env, capture_output=True, timeout=self.timeout)
                if npm.returncode:
                    return blocked(stage, "离线依赖安装失败，请检查宿主平台的 npm 缓存")
                stage = "vite"
                port = _port()
                origin = f"http://127.0.0.1:{port}"
                vite_args = [self.node, str(project / "node_modules/vite/bin/vite.js")]
                if sample_api is not None:
                    proxy_config = project / "vite.sample-api.config.ts"
                    proxy_config.write_text(
                        "import { defineConfig } from 'vite'\n"
                        "import vue from '@vitejs/plugin-vue'\n"
                        "export default defineConfig({ plugins: [vue()], server: { proxy: { '/api': { target: "
                        + json.dumps(sample_api.origin) + " } } } })\n",
                        encoding="utf-8", newline="\n",
                    )
                    vite_args.extend(["--config", str(proxy_config)])
                vite_args.extend(["--host", "127.0.0.1", "--port", str(port), "--strictPort"])
                vite = self.launch(vite_args, cwd=project, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    _wait_for_http(origin, vite)
                    stage = "browser"
                    screenshots = project / "screenshots"
                    screenshots.mkdir()
                    script = Path(__file__).with_name(
                        "sample_api_check.cjs" if sample_api is not None else "browser_check.cjs"
                    )
                    if self.chrome:
                        env["FRONTCRAFT_CHROME"] = str(self.chrome)
                    if self.checkpoints:
                        env["FRONTCRAFT_CHECKPOINTS"] = str(self.checkpoints)
                    if evaluation:
                        env["FRONTCRAFT_EVALUATION"] = evaluation
                    node = self.run([self.node, str(script)], cwd=project, capture_output=True, timeout=self.timeout,
                                    env={**env, "PW_LOCAL": str(self.playwright_path), "FRONTCRAFT_BROWSER_ORIGIN": origin,
                                         "FRONTCRAFT_BROWSER_EVIDENCE": str(screenshots),
                                         "FRONTCRAFT_BROWSER_LAYOUT": spec["layout"],
                                         "FRONTCRAFT_REPAIR_FIXTURE": fixture or "",
                                         "FRONTCRAFT_REPAIR_ATTEMPT": str(attempt)})
                finally:
                    if vite.poll() is None:
                        vite.terminate()
                    try:
                        vite.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        vite.kill()
                        vite.wait(timeout=5)

                try:
                    raw = json.loads(node.stdout.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    return blocked(stage, "浏览器脚本未返回有效报告")
                if not isinstance(raw, dict):
                    return blocked(stage, "浏览器脚本报告格式无效")
                result, step = raw.get("result"), raw.get("step")
                if result == "blocked" and step == "chrome":
                    return blocked("chrome", "Playwright 或本机 Chrome 无法启动")
                if result == "blocked" and step == "timeout":
                    return blocked("timeout", "浏览器检查超时")
                browser_version = raw.get("browserVersion", "")
                if not isinstance(browser_version, str) or not re.fullmatch(r"\d+(?:\.\d+){3}", browser_version):
                    return blocked(stage, "浏览器脚本报告缺少有效版本")
                sample_steps = {"list", "filter", "pagination", "detail", "external_requests"}
                if result == "passed" and step == "done" and node.returncode == 0:
                    summary = "T11 本地样例 API 检查通过" if sample_api is not None else "T06/T08 浏览器检查通过"
                elif result == "failed" and isinstance(step, str) and (
                    step in STEPS or step in sample_steps or step in {f"viewport_{w}" for w in WIDTHS}
                ):
                    summary = (f"T11 {step} 检查失败" if sample_api is not None and step in sample_steps
                               else STEPS.get(step, f"T08 {step.removeprefix('viewport_')}px 布局或键盘断言失败"))
                else:
                    return blocked(stage, "浏览器脚本结果无效")

                stage = "evidence"
                samples = raw.get("viewports")
                if not isinstance(samples, list) or len(samples) > len(WIDTHS):
                    return blocked(stage, "浏览器视口证据无效")
                viewports = []
                content = []
                for width, item in zip(WIDTHS, samples):
                    if not isinstance(item, dict) or item.get("width") != width or type(item.get("overflow")) is not int:
                        return blocked(stage, "浏览器视口证据无效")
                    expected_drawer = spec["layout"] == "table-drawer" or width < 1024
                    if item.get("drawer") is not expected_drawer or item["overflow"] < 0:
                        return blocked(stage, "浏览器视口证据无效")
                    if result == "passed" and item["overflow"] != 0:
                        return blocked(stage, "通过报告包含溢出数据")
                    viewports.append({"width": width, "overflow": item["overflow"], "drawer": expected_drawer})
                    filename = f"{width}.png"
                    try:
                        screenshot = (screenshots / filename).read_bytes()
                    except OSError:
                        if result == "passed":
                            return blocked(stage, "浏览器视口证据缺失")
                        continue
                    content.append((filename, screenshot))
                if result == "passed" and evaluation:
                    try:
                        checkpoints = json.loads(self.checkpoints.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        return blocked(stage, "评测检查点文件缺失或格式错误")
                    if not isinstance(checkpoints, dict) or not checkpoints.get(evaluation):
                        return blocked(stage, "评测检查点缺失")
                    summary = f"{evaluation} 浏览器检查通过"
                short_flow = evaluation in ("basic-documents", "empty-list")
                if result == "passed" and len(viewports) != (0 if short_flow else len(WIDTHS)):
                    return blocked(stage, "浏览器视口证据不完整")
                evidence = []
                if content:
                    directory = uuid.uuid4().hex
                    (self.evidence_root / directory).mkdir(parents=True)
                    for filename, screenshot in content:
                        relative = f"{directory}/{filename}"
                        (self.evidence_root / relative).write_bytes(screenshot)
                        evidence.append({"kind": "screenshot", "path": relative,
                                         "sha256": hashlib.sha256(screenshot).hexdigest()})
                report = {**identity, "result": result, "stage": "browser", "summary": summary, "step": step,
                          "browserVersion": browser_version, "viewports": viewports, "evidence": evidence}
                if sample_api is not None:
                    api_requests = sample_api.requests
                    report.update(apiMode="local-sample", apiRequests=api_requests)
                    if result == "passed" and not self._has_t11_requests(api_requests):
                        report.update(result="failed", stage="api_evidence", summary="本地 API 未收到完整的列表、筛选、分页和详情请求")
                return report
        except subprocess.TimeoutExpired:
            return blocked("timeout", "浏览器检查超时")
        except OSError:
            messages = {"install": "离线工程或 npm 不可用", "vite": "本地 Vite 未能启动",
                        "browser": "浏览器进程不可用", "evidence": "浏览器证据不可用",
                        "sample_api": "本机样例 API 无法启动"}
            return blocked(stage, messages.get(stage, "本地浏览器检查不可用"))
        finally:
            if sample_api is not None:
                sample_api.close()

    @staticmethod
    def _has_t11_requests(requests: list[dict[str, Any]]) -> bool:
        has_list = any(
            request["method"] == "GET" and request["path"] == "/api/documents" and request["status"] == 200
            and request["query"].get("page") == "1" and request["query"].get("size") == "10"
            for request in requests
        )
        has_filter = any(
            request["method"] == "GET" and request["path"] == "/api/documents" and request["status"] == 200
            and request["query"].get("name") == "接入" and request["query"].get("status") == "FAILED"
            for request in requests
        )
        has_second_page = any(
            request["method"] == "GET" and request["path"] == "/api/documents" and request["status"] == 200
            and request["query"].get("page") == "2" and request["query"].get("size") == "10"
            for request in requests
        )
        has_detail = any(
            request["method"] == "GET" and request["status"] == 200
            and re.fullmatch(r"/api/documents/doc-\d{3}", request["path"])
            for request in requests
        )
        return has_list and has_filter and has_second_page and has_detail
