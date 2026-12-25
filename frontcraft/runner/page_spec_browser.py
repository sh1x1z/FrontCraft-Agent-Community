"""Check a confirmed synthetic ticket PageSpec in a standalone local browser."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from engine.natural_language_spec import validate_ticket_page_spec
from generator.migration_drill import ticket_project_files

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "runner" / "ticket_migration_check.cjs"
_ENVIRONMENT_KEYS = (
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    "HOMEDRIVE", "HOMEPATH", "COMSPEC", "PATHEXT", "LANG", "LC_ALL",
)


def _browser_environment(cache: Path, playwright_path: Path, title: str, chrome: Path | None) -> dict[str, str]:
    environment = {key: os.environ[key] for key in _ENVIRONMENT_KEYS if key in os.environ}
    environment.update({"npm_config_cache": str(cache), "npm_config_offline": "true",
                        "npm_config_update_notifier": "false", "PW_LOCAL": str(playwright_path),
                        "FRONTCRAFT_TICKET_TITLE": title})
    if chrome is not None:
        environment["FRONTCRAFT_CHROME"] = str(chrome)
    return environment


class PageSpecBrowserCheck:
    def __init__(self, cache: str | Path, evidence_root: str | Path, playwright_path: str | Path,
                 chrome: str | Path | None = None, *, node: str | None = None, npm: str | None = None, timeout: int = 150):
        self.cache = Path(cache).resolve()
        self.evidence_root = Path(evidence_root).resolve()
        self.playwright_path = Path(playwright_path).resolve()
        self.chrome = Path(chrome).resolve() if chrome is not None else None
        self.node = node or shutil.which("node") or "node"
        npm_command = "npm.cmd" if os.name == "nt" else "npm"
        self.npm = npm or shutil.which(npm_command) or npm_command
        self.timeout = timeout

    def __call__(self, spec: dict[str, Any], *, build_project_hash: str | None = None) -> dict[str, Any]:
        report_id = f"page-browser-{uuid.uuid4().hex[:12]}"
        identity = {"id": report_id, "projectHash": None, "result": "blocked", "stage": "template"}
        if not validate_ticket_page_spec(spec):
            return {**identity, "summary": "PageSpec 不符合固定合成工单规格"}
        try:
            files = ticket_project_files(spec)
            project_hash = hashlib.sha256(json.dumps(
                files, sort_keys=True, ensure_ascii=False
            ).encode("utf-8")).hexdigest()
        except (OSError, TypeError, ValueError):
            return {**identity, "summary": "固定合成工程模板不可用"}
        identity["projectHash"] = project_hash
        if build_project_hash != project_hash:
            return {**identity, "summary": "浏览器检查规格与已通过构建不一致"}
        if (not self.cache.is_dir() or not (self.playwright_path / "package.json").is_file()
                or (self.chrome is not None and not self.chrome.is_file()) or not CHECK.is_file()):
            return {**identity, "stage": "tools", "summary": "本机离线浏览器检查工具不可用"}

        evidence = self.evidence_root / report_id
        try:
            evidence.mkdir(parents=True, exist_ok=False)
        except OSError:
            return {**identity, "stage": "evidence", "summary": "浏览器证据目录不可用"}
        env = _browser_environment(self.cache, self.playwright_path, spec["page"]["title"], self.chrome)
        env["FRONTCRAFT_TICKET_DESCRIPTION"] = spec["page"]["description"]
        env["FRONTCRAFT_TICKET_REASON"] = spec["page"]["reasonLabel"]
        if "presentation" in spec:
            env["FRONTCRAFT_TICKET_DISPLAY"] = json.dumps(spec["presentation"])
        try:
            with TemporaryDirectory(prefix="frontcraft-page-spec-") as temporary:
                project = Path(temporary)
                for name, content in files.items():
                    target = project / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8", newline="\n")
                install = subprocess.run(
                    [self.npm, "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"],
                    cwd=project, env=env, capture_output=True, timeout=self.timeout,
                )
                if install.returncode:
                    return {**identity, "stage": "install", "summary": "独立工程离线安装失败"}
                build = subprocess.run([self.npm, "run", "build"], cwd=project, env=env,
                                       capture_output=True, timeout=self.timeout)
                if build.returncode:
                    return {**identity, "result": "failed", "stage": "build", "summary": "独立工程构建失败"}
                with socket.socket() as listener:
                    listener.bind(("127.0.0.1", 0))
                    port = listener.getsockname()[1]
                origin = f"http://127.0.0.1:{port}"
                env.update({"FRONTCRAFT_TICKET_ORIGIN": origin, "FRONTCRAFT_TICKET_EVIDENCE": str(evidence)})
                vite = subprocess.Popen(
                    [self.node, "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", str(port),
                     "--strictPort"], cwd=project, env=env, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and vite.poll() is None:
                        try:
                            with opener.open(origin, timeout=1) as response:
                                if response.status == 200 and vite.poll() is None:
                                    break
                        except OSError:
                            time.sleep(0.1)
                    else:
                        return {**identity, "stage": "vite", "summary": "独立预览服务未就绪"}
                    browser = subprocess.run(
                        [self.node, str(CHECK)], cwd=ROOT, env=env, capture_output=True,
                        timeout=self.timeout,
                    )
                finally:
                    if vite.poll() is None:
                        vite.terminate()
                    try:
                        vite.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        vite.kill()
                        vite.wait(timeout=5)
                evidence_report = json.loads(browser.stdout)
                (evidence / "report.json").write_text(
                    json.dumps(evidence_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                if evidence_report.get("result") == "blocked":
                    return {**identity, "stage": "browser", "summary": "本机浏览器环境未取得完整证据"}
                if browser.returncode or evidence_report.get("result") != "passed":
                    return {**identity, "result": "failed", "stage": "browser", "summary": "页面浏览器断言失败",
                            "evidenceId": report_id}
                return {**identity, "result": "passed", "stage": "browser", "summary": "独立页面浏览器检查通过",
                        "browserVersion": evidence_report.get("browserVersion"), "evidenceId": report_id}
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return {**identity, "stage": "tools", "summary": "本机浏览器检查未取得完整证据"}
