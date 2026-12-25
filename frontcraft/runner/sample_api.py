"""A fixed synthetic document API for loopback-only acceptance runs."""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit
from typing import Any

from generator.samples import sample_documents


_STATUSES = {"PENDING", "PROCESSING", "READY", "FAILED"}
_QUERY_KEYS = {"name", "status", "page", "size"}
_MAX_REQUESTS = 256


class _SampleHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self):
        self.documents = sample_documents()
        self.request_log: list[dict[str, Any]] = []
        self.request_lock = threading.Lock()
        super().__init__(("127.0.0.1", 0), _SampleRequestHandler)

    def record(self, method: str, path: str, query: dict[str, str], status: int) -> None:
        with self.request_lock:
            if len(self.request_log) < _MAX_REQUESTS:
                self.request_log.append({"method": method, "path": path, "query": query, "status": status})


class _SampleRequestHandler(BaseHTTPRequestHandler):
    server: _SampleHttpServer

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        try:
            values = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=False, max_num_fields=8)
            if any(key not in _QUERY_KEYS or len(items) != 1 for key, items in values.items()):
                raise ValueError("invalid query")
            query = {key: items[0] for key, items in values.items()}
            if parsed.path == "/api/documents":
                payload, status = self._list_documents(query), 200
            else:
                match = re.fullmatch(r"/api/documents/([^/]+)", parsed.path)
                if match:
                    identifier = unquote(match.group(1))
                    document = next((item for item in self.server.documents if item["id"] == identifier), None)
                    payload, status = (document, 200) if document else ({"message": "Document not found"}, 404)
                else:
                    payload, status = {"message": "Not found"}, 404
        except ValueError:
            query = {}
            payload, status = {"message": "Invalid request"}, 400
        self.server.record("GET", parsed.path, query, status)
        self._send_json(status, payload)

    def do_POST(self) -> None:
        self._method_not_allowed()

    do_PUT = do_POST
    do_PATCH = do_POST
    do_DELETE = do_POST
    do_OPTIONS = do_POST

    def _list_documents(self, query: dict[str, str]) -> dict[str, Any]:
        status_filter = query.get("status", "")
        if status_filter and status_filter not in _STATUSES:
            raise ValueError("invalid status")
        try:
            page = int(query.get("page", "1"))
            size = int(query.get("size", "10"))
        except ValueError as error:
            raise ValueError("invalid page") from error
        if page < 1 or size < 1 or size > 100:
            raise ValueError("invalid page")
        name_filter = query.get("name", "").lower()
        matched = [
            item for item in self.server.documents
            if name_filter in str(item["name"]).lower()
            and (not status_filter or item["status"] == status_filter)
        ]
        start = (page - 1) * size
        return {"items": matched[start:start + size], "total": len(matched), "page": page, "size": size}

    def _method_not_allowed(self) -> None:
        parsed = urlsplit(self.path)
        self.server.record(self.command, parsed.path, {}, 405)
        self._send_json(405, {"message": "Method not allowed"})

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self) -> None:
        parsed = urlsplit(self.path)
        self.server.record("HEAD", parsed.path, {}, 405)
        self._send_json(405, {"message": "Method not allowed"})

    def log_message(self, format: str, *args: Any) -> None:
        return


class SampleDocumentApi:
    """Start and stop the fixed document API on an ephemeral loopback port."""

    def __init__(self):
        self._server: _SampleHttpServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> SampleDocumentApi:
        if self._server is not None:
            return self
        server = _SampleHttpServer()
        thread = threading.Thread(target=server.serve_forever, name="frontcraft-sample-api", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            server.server_close()
            raise
        self._server, self._thread = server, thread
        return self

    def close(self) -> None:
        server, thread = self._server, self._thread
        self._server = self._thread = None
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=5)

    @property
    def origin(self) -> str:
        if self._server is None:
            raise RuntimeError("样例 API 尚未启动")
        return f"http://127.0.0.1:{self._server.server_port}"

    @property
    def requests(self) -> list[dict[str, Any]]:
        if self._server is None:
            return []
        with self._server.request_lock:
            return [dict(item, query=dict(item["query"])) for item in self._server.request_log]

    def __enter__(self) -> SampleDocumentApi:
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
