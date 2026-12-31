"""``tot ui``: the page, served to this computer only, with no dependencies."""

from __future__ import annotations

import json
import os
import sys
import traceback
import webbrowser
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

from location_agent.agent import Agent
from location_agent.ui.service import respond

HOST = "127.0.0.1"
MAX_BODY = 64 * 1024
REQUEST_HEADER = "X-ToT-Request"
_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/engine.js": ("engine.js", "text/javascript; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}
_SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self' blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class LocalServer(ThreadingHTTPServer):
    """Serves one agent on the loopback address."""

    daemon_threads = True
    # On Windows this option would let two programs share the port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int, agent: Agent, memory_path: Path):
        self.agent = agent
        self.memory_path = memory_path
        super().__init__((HOST, port), _Handler)

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.server_address[1]}/"


class _Handler(BaseHTTPRequestHandler):
    server: LocalServer
    server_version = "tot"
    sys_version = ""

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if not self._is_local_request():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "this page is only for this computer"})
        elif path == "/config.json":
            self._send_json(
                HTTPStatus.OK, {"engine": "local", "saved_in": str(self.server.memory_path)}
            )
        elif path in _STATIC:
            name, content_type = _STATIC[path]
            content = (files("location_agent.ui") / "static" / name).read_bytes()
            self._send(HTTPStatus.OK, content, content_type)
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    do_HEAD = do_GET

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        # Another website cannot send this header here without the browser asking
        # this server first, and it never agrees.
        if not self._is_local_request() or self.headers.get(REQUEST_HEADER) != "1":
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "this page is only for this computer"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self.close_connection = True
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "request too large"})
            return
        body = self.rfile.read(length)
        if not path.startswith("/api/"):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        if path == "/api/export":
            self._send(HTTPStatus.OK, self.server.memory_path.read_bytes(), "application/json")
            return
        try:
            status, answer = respond(
                self.server.agent, path.removeprefix("/api/"), body.decode("utf-8", "replace")
            )
        except Exception:
            traceback.print_exc()
            status = 500
            answer = json.dumps(
                {"error": "Something went wrong. Details are in the window where tot ui runs."}
            )
        self._send(status, answer.encode("utf-8"), "application/json")

    def _is_local_request(self) -> bool:
        """Reject other sites that point their own domain name at this address."""
        host = urlsplit(f"//{self.headers.get('Host', '')}").hostname
        return host in {HOST, "localhost"}

    def _send_json(self, status: int, payload: dict[str, object]) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json")

    def _send(self, status: int, content: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        for name, value in _SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def log_message(self, format: str, *args: object) -> None:
        """Keep the terminal quiet; errors are printed where they happen."""


def start(folder: Path, port: int) -> LocalServer:
    """Open the memory and the port, or any free port if that one is taken."""
    agent = Agent(runtime_dir=folder)
    memory_path = folder / "location_memory.json"
    try:
        return LocalServer(port, agent, memory_path)
    except (OSError, OverflowError):
        return LocalServer(0, agent, memory_path)


def serve(
    folder: Path,
    *,
    port: int,
    open_browser: bool = True,
    output: Callable[[str], None] = print,
) -> None:
    """Run until Ctrl+C."""
    with start(folder, port) as server:
        if port not in (0, server.server_address[1]):
            output(f"Port {port} is not available, so I picked another one.")
        output(f"Train of Thought Agent is running at {server.url}")
        output(f"Only this computer can open it. Memory: {server.memory_path}")
        output("Press Ctrl+C here to stop.")
        sys.stdout.flush()
        if open_browser and not webbrowser.open(server.url):
            output("I could not open a browser. Copy the address above into one.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            output("\nStopped. Your memory is saved.")
