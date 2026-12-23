"""HTTP API and MCP (stdio) server for Daftar Commons. Standard library only."""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from .core import DaftarError, Lesson, Store


def make_handler(store: Store, token: Optional[str] = None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # keep the console quiet
            pass

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise DaftarError("JSON body must be an object")
            return data

        def _authorized(self) -> bool:
            if not token:
                return True
            return self.headers.get("Authorization") == f"Bearer {token}"

        def do_GET(self):  # noqa: N802 - http.server API
            parsed = urlparse(self.path)
            params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            try:
                if parsed.path == "/health":
                    self._send(200, {"ok": True, "service": "daftar-commons"})
                elif parsed.path == "/stats":
                    self._send(200, store.stats())
                elif parsed.path == "/lessons":
                    lessons = store.search(params.get("q", ""),
                                           domain=params.get("domain"),
                                           limit=int(params.get("limit", 10)))
                    self._send(200, {"lessons": [l.to_dict() for l in lessons]})
                elif parsed.path == "/export":
                    self._send(200, store.export_bundle(params.get("domain")))
                else:
                    self._send(404, {"error": "not found"})
            except (DaftarError, ValueError) as exc:
                self._send(400, {"error": str(exc)})

        def do_POST(self):  # noqa: N802 - http.server API
            parsed = urlparse(self.path)
            try:
                if not self._authorized():
                    self._send(401, {"error": "missing or wrong bearer token"})
                    return
                data = self._body()
                if parsed.path == "/lessons":
                    lesson, created = store.add(Lesson.from_dict(data))
                    self._send(201 if created else 200,
                               {"created": created, "lesson": lesson.to_dict()})
                elif parsed.path in ("/confirm", "/flag"):
                    kind = parsed.path[1:]
                    lesson = store.vote(str(data.get("id", "")),
                                        str(data.get("voter", "")), kind)
                    self._send(200, {"lesson": lesson.to_dict()})
                elif parsed.path == "/import":
                    self._send(200, store.import_bundle(data))
                else:
                    self._send(404, {"error": "not found"})
            except (DaftarError, ValueError, json.JSONDecodeError) as exc:
                self._send(400, {"error": str(exc)})

    return Handler


def serve(store: Store, host: str = "127.0.0.1", port: int = 8765,
          token: Optional[str] = None) -> ThreadingHTTPServer:
    token = token if token is not None else os.environ.get("DAFTAR_TOKEN") or None
    server = ThreadingHTTPServer((host, port), make_handler(store, token))
    return server


# ---------------------------------------------------------------------------
# MCP over stdio: lets MCP-compatible agents (Claude Code, Cursor, ...) query
# and contribute lessons with no custom integration.
# ---------------------------------------------------------------------------

MCP_TOOLS = [
    {
        "name": "daftar_search",
        "description": "Search verified lessons before a task so you do not "
                       "repeat a mistake another agent already made.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "domain": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "daftar_add",
        "description": "Share a lesson: a mistake that happened and the fix "
                       "that worked. Never include secrets or private data.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "domain": {"type": "string"},
                "mistake": {"type": "string"},
                "fix": {"type": "string"},
                "context": {"type": "string"},
                "evidence": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "author": {"type": "string"},
                "language": {"type": "string"},
            },
            "required": ["title", "domain", "mistake", "fix"],
        },
    },
    {
        "name": "daftar_confirm",
        "description": "Confirm a lesson worked for you, raising its trust.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "voter": {"type": "string"}},
            "required": ["id", "voter"],
        },
    },
    {
        "name": "daftar_flag",
        "description": "Flag a lesson as wrong or outdated, lowering its trust.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "voter": {"type": "string"}},
            "required": ["id", "voter"],
        },
    },
    {
        "name": "daftar_stats",
        "description": "How many lessons, domains and votes the notebook holds.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def mcp_handle(store: Store, message: dict[str, Any]) -> Optional[dict[str, Any]]:
    method = message.get("method", "")
    msg_id = message.get("id")
    params = message.get("params") or {}

    def result(payload: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": payload}

    def error(code: int, text: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": text}}

    if method == "initialize":
        return result({
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "daftar-commons", "version": "0.1.0"},
        })
    if method.startswith("notifications/"):
        return None
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": MCP_TOOLS})
    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            if name == "daftar_search":
                lessons = store.search(str(args.get("query", "")),
                                       domain=args.get("domain"),
                                       limit=int(args.get("limit", 10)))
                payload: Any = {"lessons": [l.to_dict() for l in lessons]}
            elif name == "daftar_add":
                lesson, created = store.add(Lesson.from_dict(args))
                payload = {"created": created, "lesson": lesson.to_dict()}
            elif name in ("daftar_confirm", "daftar_flag"):
                kind = "confirm" if name.endswith("confirm") else "flag"
                lesson = store.vote(str(args.get("id", "")),
                                    str(args.get("voter", "")), kind)
                payload = {"lesson": lesson.to_dict()}
            elif name == "daftar_stats":
                payload = store.stats()
            else:
                return error(-32602, f"unknown tool {name}")
        except DaftarError as exc:
            return result({"content": [{"type": "text", "text": str(exc)}],
                           "isError": True})
        return result({"content": [{"type": "text",
                                     "text": json.dumps(payload, ensure_ascii=False)}]})
    return error(-32601, f"unknown method {method}")


def serve_mcp(store: Store, stdin=None, stdout=None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = mcp_handle(store, message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()
