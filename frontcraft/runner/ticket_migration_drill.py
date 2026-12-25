"""Offline build and browser acceptance for the second synthetic contract."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "runner" / "ticket_migration_check.cjs"


def _port() -> int:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return int(server.getsockname()[1])


def _wait(origin: str, process: subprocess.Popen, timeout: float = 25) -> None:
    deadline = time.monotonic() + timeout
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with opener.open(origin, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.15)
    raise RuntimeError("Vite preview did not become ready")


def _run(command: list[str], *, cwd: Path, timeout: int = 180, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {Path(command[0]).name}\n"
                           f"{result.stdout.decode(errors='replace')}\n{result.stderr.decode(errors='replace')}")
    return result


def run_acceptance(output: Path, npm_cache: Path, playwright_path: Path, chrome: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="frontcraft-t15-") as temporary:
        temp = Path(temporary)
        generated = temp / "generated"
        result = subprocess.run([sys.executable, "-m", "generator.migration_drill", "--output", str(generated)],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=False)
        if result.returncode:
            raise RuntimeError(result.stderr)
        project = temp / "unpacked" / "tickets"
        project.parent.mkdir(parents=True)
        with zipfile.ZipFile(generated / "tickets.zip") as archive:
            archive.extractall(project)
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        node = shutil.which("node")
        if not npm or not node or not npm_cache.is_dir() or not (playwright_path / "package.json").is_file():
            raise RuntimeError("Node/npm, offline cache or Playwright is unavailable")
        _run([npm, "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund", "--cache", str(npm_cache)], cwd=project)
        _run([npm, "run", "build"], cwd=project)
        entry = (project / "dist/index.html").read_bytes()
        (output / "ticket-build.json").write_text(json.dumps({
            "result": "passed", "entrySha256": hashlib.sha256(entry).hexdigest(),
        }) + "\n", encoding="utf-8")

        port = _port()
        origin = f"http://127.0.0.1:{port}"
        environment = os.environ.copy()
        environment.update({"FRONTCRAFT_TICKET_ORIGIN": origin,
                            "FRONTCRAFT_TICKET_EVIDENCE": str(output),
                            "FRONTCRAFT_CHROME": str(chrome),
                            "PW_LOCAL": str(playwright_path)})
        vite_entry = project / "node_modules" / "vite" / "bin" / "vite.js"
        vite = subprocess.Popen([node, str(vite_entry), "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
                                cwd=project, env=environment, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            _wait(origin, vite)
            browser = _run([node, str(CHECK)], cwd=project, timeout=90, env=environment)
            report = json.loads(browser.stdout.decode("utf-8"))
            report.update({"build": "passed", "install": "npm ci --offline passed", "export": "independent ZIP unpacked"})
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return report
        finally:
            if vite.poll() is None:
                vite.terminate()
            try:
                vite.wait(timeout=5)
            except subprocess.TimeoutExpired:
                vite.kill()
                vite.wait(timeout=5)


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="独立复跑第二份合成工单契约的 ZIP、构建、Mock 与浏览器验收")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts" / "t15-ticket-migration")
    parser.add_argument("--npm-cache", type=Path, default=Path.home() / ".npm-cache")
    parser.add_argument("--playwright-path", type=Path,
                        default=Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright")
    parser.add_argument("--chrome", type=Path, default=Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"))
    args = parser.parse_args()
    report = run_acceptance(args.output.resolve(), args.npm_cache.resolve(), args.playwright_path.resolve(), args.chrome.resolve())
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report.get("result") == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
