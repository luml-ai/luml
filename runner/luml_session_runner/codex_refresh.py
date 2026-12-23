import json
import os
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

from luml_session_runner.codex_login import generation, login_file, parse_login
from luml_session_runner.files import publish, read_session_file


class SessionLogin:
    def __init__(self, folder: Path, shared: Path) -> None:
        self.request: Path = folder / "codex-refresh"
        self.shared: Path = shared
        self.handle: str = secrets.token_urlsafe(32)
        self.previous: str | None = None
        self.reply: bytes = b""
        self.closed: threading.Event = threading.Event()
        current = read_session_file(shared)
        self.version: str = generation(current)
        data = json.loads(current)
        data["tokens"]["refresh_token"] = self.handle
        # The CLI compares and replaces this file after refresh. Each CLI needs
        # its own copy so one writer cannot invalidate another writer's update.
        publish(folder / "home/.codex/auth.json", json.dumps(data))

    def refresh(self, token: str) -> bytes | None:
        # The CLI can retry if the first response was lost before it saved the login.
        if self.previous and secrets.compare_digest(
            token.encode(), self.previous.encode()
        ):
            return self.reply
        if not secrets.compare_digest(token.encode(), self.handle.encode()):
            return None
        failed = self.request.with_name("codex-refresh-failed")
        failed.unlink(missing_ok=True)
        publish(self.request, self.version)
        deadline = time.monotonic() + 100
        while self.request.exists():
            if time.monotonic() >= deadline or self.closed.wait(0.05):
                raise TimeoutError
        if failed.exists():
            raise OSError("Codex refresh failed")
        updated = read_session_file(self.shared)
        tokens = parse_login(updated).tokens
        self.version = generation(updated)
        self.previous, self.handle = self.handle, secrets.token_urlsafe(32)
        self.reply = json.dumps(
            {
                "access_token": tokens.access_token,
                "id_token": tokens.id_token,
                "refresh_token": self.handle,
            }
        ).encode()
        return self.reply


def handler(login: SessionLogin) -> type[BaseHTTPRequestHandler]:
    class RefreshHandler(BaseHTTPRequestHandler):
        timeout: ClassVar[float | None] = 5.0

        def log_message(self, *args: object, **kwargs: object) -> None:
            pass

        def do_POST(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if self.path != "/oauth/token" or not 0 < length <= 4096:
                    self.send_error(400)
                    return
                data = json.loads(self.rfile.read(length))
                if (
                    not isinstance(data, dict)
                    or data.get("grant_type") != "refresh_token"
                    or not isinstance(token := data.get("refresh_token"), str)
                    or (body := login.refresh(token)) is None
                ):
                    self.send_error(403)
                    return
            except OSError, ValueError:
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return RefreshHandler


def launch(folder: Path, args: list[str]) -> int:
    shared = login_file(folder.parents[1], os.environ["CODEX_AUTH_JSON"])
    login = SessionLogin(folder, shared)
    with HTTPServer(("127.0.0.1", 0), handler(login)) as server:
        endpoint = f"http://127.0.0.1:{server.server_port}/oauth/token"
        env = os.environ | {"CODEX_REFRESH_TOKEN_URL_OVERRIDE": endpoint}
        for key in ("no_proxy", "NO_PROXY"):
            if key in env:
                env[key] = f"{env[key]},127.0.0.1"
        env.setdefault("NO_PROXY", "127.0.0.1")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            return subprocess.call(args, env=env)
        finally:
            login.closed.set()
            server.shutdown()
            worker.join()
