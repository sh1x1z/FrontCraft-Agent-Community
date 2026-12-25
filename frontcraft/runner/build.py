"""Build the trusted document and ticket templates in an offline Linux container."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from generator import document_files, document_spec
from generator.migration_drill import ticket_project_files
from engine.page_spec import normalize_page_spec

# M1 Node 24.15.0 bookworm-slim, linux/amd64. Never resolve a mutable tag online.
IMAGE = 'node@sha256:4e6b70dd6cbfc88c8157ba19aa3d9f9cce6ba4703576d55459e45efcbc9c5f5d'
SCRIPT = '''
tar xf -
export HOME=/tmp npm_config_cache=/tmp/cache
npm ci --offline --ignore-scripts --no-audit --no-fund || exit 20
test -d node_modules/@rolldown/binding-linux-x64-gnu && test -d node_modules/lightningcss-linux-x64-gnu || exit 20
npm run typecheck || exit 21
node_modules/.bin/vite build || exit 22
test -s dist/index.html || exit 22
sha256sum dist/index.html dist/assets/* > checksums
printf 'BUILD_OK %s\\n' "$(sha256sum checksums | cut -d ' ' -f1)"
'''


def cached_packages(cache: Path, packages):
    # Never mount the user's npm cache: only pass verified lockfile content blobs.
    for package in packages:
        if 'integrity' not in package or any(
            key in package and target not in package[key]
            for key, target in [('os', 'linux'), ('cpu', 'x64'), ('libc', 'glibc')]
        ):
            continue
        algorithm, encoded = package['integrity'].split('-', 1)
        if algorithm != 'sha512':
            raise ValueError('锁文件需要 SHA-512 完整性校验')
        digest = base64.b64decode(encoded, validate=True).hex()
        relative = f'_cacache/content-v2/sha512/{digest[:2]}/{digest[2:4]}/{digest[4:]}'
        content = (cache / relative).read_bytes()
        if hashlib.sha512(content).hexdigest() != digest:
            raise FileNotFoundError('离线缓存校验失败')
        yield relative, content


def _archive(files, cache):
    stream = io.BytesIO()
    packages = json.loads(files['package-lock.json'])['packages'].values()
    with tarfile.open(fileobj=stream, mode='w') as archive:
        def add(name, content):
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))

        for name, text in sorted(files.items()):
            add(name, text.encode())
        for relative, content in cached_packages(cache, packages):
            add('cache/' + relative, content)
    return stream.getvalue()


def _docker(args, *, timeout, payload=b''):
    host = 'npipe:////./pipe/dockerDesktopLinuxEngine' if os.name == 'nt' else 'unix:///var/run/docker.sock'
    env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'TEMP', 'TMP') if key in os.environ}
    # An empty CLI config also prevents automatic proxy injection into the container.
    with TemporaryDirectory() as config:
        return subprocess.run(['docker', '--host', host, '--config', config, *args], input=payload,
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)


def docker_preflight():
    """Bounded read-only checks; only an actual build can prove container startup."""
    timeout = 5
    report = {'image': IMAGE, 'result': 'blocked', 'timeoutSeconds': timeout}
    checks = [
        ('engine', '引擎', ['version', '--format', '{{.Server.Version}}']),
        ('image', '本地固定镜像', ['image', 'inspect', '--format', '{{.Os}}/{{.Architecture}}', IMAGE]),
        ('list', '容器列表', ['ps', '-a', '--no-trunc', '--filter', 'status=created', '--filter',
                            'ancestor=' + IMAGE, '--format', '{{.ID}} {{json .Command}}']),
    ]
    try:
        for stage, label, args in checks:
            process = _docker(args, timeout=timeout)
            if process.returncode:
                return {**report, 'stage': stage, 'summary': f'Docker {label}查询失败', 'exitCode': process.returncode}
            if stage == 'engine' and re.fullmatch(rb'\d+(?:\.\d+){2}', process.stdout.strip()):
                report['engineVersion'] = process.stdout.strip().decode('ascii')

        # A stuck start can leave version and image queries responsive. Never log container commands.
        builds = [line.split(b' ', 1)[0] for line in process.stdout.splitlines()
                  if re.match(rb'^[0-9a-f]{64} ', line) and b'npm ci --offline --ignore-scripts --no-audit --no-fund' in line
                  and b'BUILD_OK' in line]
        report['createdBuilds'] = len(builds)
        if builds:
            stage, label = 'container', 'Created 构建容器状态'
            process = _docker(['container', 'inspect', '--format', '{{.State.Status}}', builds[0].decode('ascii')],
                              timeout=timeout)
            # Auto-removal between ps and inspect is normal for a concurrent build.
            if process.returncode and b'No such container' not in process.stdout and b'No such object' not in process.stdout:
                return {**report, 'stage': stage, 'summary': f'Docker {label}查询失败', 'exitCode': process.returncode}
    except subprocess.TimeoutExpired:
        return {**report, 'stage': stage, 'summary': f'Docker {label}查询超时（{timeout} 秒）'}
    except OSError:
        return {**report, 'stage': stage, 'summary': '本机 Docker CLI 不可用'}
    return {**report, 'result': 'passed', 'stage': 'ready', 'summary': 'Docker 只读预检通过'}


def _execute(payload: bytes):
    return _docker([
        'run', '--pull=never', '--rm', '-i',
        '--platform=linux/amd64', '--network=none', '--read-only', '--user=node',
        '--cpus=2', '--memory=2g', '--pids-limit=128', '--cap-drop=ALL',
        '--security-opt=no-new-privileges', '--tmpfs=/tmp:rw,exec,nosuid,nodev,size=512m,mode=1777',
        '--workdir=/tmp', IMAGE, 'timeout', '-k', '5', '120', 'sh', '-ec', SCRIPT,
    ], payload=payload, timeout=150)


class DockerBuild:
    def __init__(self, cache: Path):
        self.cache = cache

    def __call__(self, spec: dict) -> dict:
        try:
            expected = document_spec(spec['layout'])
            spec = normalize_page_spec(spec)
            if spec['layout'] == 'split' and spec['detail'].get('emphasizeFailure') is True:
                expected['detail']['emphasizeFailure'] = True
            if spec != expected:
                raise ValueError('仅支持固定文档样例及 B 分栏强调样式')
            files = document_files(spec)
        except OSError:
            return self._template_unavailable()
        return self._build_files(files)

    def build_ticket(self, spec: dict) -> dict:
        try:
            files = ticket_project_files(spec)
        except OSError:
            return self._template_unavailable()
        return self._build_files(files)

    @staticmethod
    def _template_unavailable() -> dict:
        return {'image': IMAGE, 'result': 'blocked', 'exitCode': None,
                'stage': 'template', 'summary': '固定样例或锁文件不可用'}

    def _build_files(self, files: dict[str, str]) -> dict:
        report = {'image': IMAGE, 'result': 'blocked', 'exitCode': None}
        report['projectHash'] = hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        try:
            payload = _archive(files, self.cache)
        except OSError:
            return {**report, 'stage': 'install', 'summary': '离线缓存缺失或校验失败，未启动构建'}
        try:
            process = _execute(payload)
        except subprocess.TimeoutExpired:
            return {**report, 'stage': 'timeout', 'summary': 'Docker 等待超时，请核对容器状态'}
        except OSError:
            return {**report, 'stage': 'docker', 'summary': '本机 Docker 不可用'}

        code = process.returncode
        report['exitCode'] = code
        marker = re.search(rb'^BUILD_OK ([0-9a-f]{64})$', process.stdout, re.MULTILINE)
        if code == 0 and marker:
            return {**report, 'result': 'passed', 'stage': 'build', 'summary': '类型检查和构建通过',
                    'outputHash': marker[1].decode()}
        if code == 21:
            diagnostic = re.search(rb'^(?:src/App\.vue|src/main\.ts|vite\.config\.ts)\(\d+,\d+\): error TS\d+',
                                   process.stdout, re.MULTILINE)
            summary = 'Vue 类型检查失败' + (' · ' + diagnostic[0].decode() if diagnostic else '')
            return {**report, 'result': 'failed', 'stage': 'typecheck', 'summary': summary}
        if code == 22:
            return {**report, 'result': 'failed', 'stage': 'build', 'summary': 'Vite 构建或产物检查失败'}
        if code == 20:
            return {**report, 'stage': 'install', 'summary': '离线依赖安装失败'}
        if code == 124:
            return {**report, 'stage': 'timeout', 'summary': '隔离构建超时'}
        return {**report, 'stage': 'docker', 'summary': 'Docker、镜像或隔离环境不可用，未取得完整证据'}
