import base64
import fcntl
import hashlib
import json
import time
from collections.abc import Generator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import httpx2
from pydantic import BaseModel, Field, ValidationError

from luml_runner_protocol import Text
from luml_session_runner.files import nofollow, publish, read_session_file

LOCK_TIMEOUT = 50
TOKEN_URL = "https://auth.openai.com/oauth/token"


class Tokens(BaseModel):
    access_token: Text
    refresh_token: Text
    id_token: Text
    account_id: Text | None = None


class Login(BaseModel):
    auth_mode: Literal["chatgpt"] = "chatgpt"
    api_key: None = Field(default=None, alias="OPENAI_API_KEY")
    tokens: Tokens
    last_refresh: datetime | None = None

    def needs_refresh(self) -> bool:
        # Match the CLI's proactive refresh window and fallback for opaque tokens.
        now = datetime.now(UTC)
        parts = self.tokens.access_token.split(".")
        if len(parts) == 3:
            with suppress(ValueError):
                claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=="))
                if isinstance(claims, dict) and isinstance(claims.get("exp"), int):
                    return claims["exp"] <= (now + timedelta(minutes=5)).timestamp()
        return (
            self.last_refresh is None
            or self.last_refresh.timestamp() < (now - timedelta(days=8)).timestamp()
        )


class Refresh(BaseModel):
    access_token: Text
    refresh_token: Text | None = None
    id_token: Text | None = None


def parse_login(login: str) -> Login:
    try:
        return Login.model_validate_json(login)
    except ValidationError:
        raise ValueError("Invalid Codex login") from None


def login_values(login: str) -> list[str]:
    auth = parse_login(login)
    return list(auth.tokens.model_dump(exclude_none=True).values())


def refresh_login(login: str, auth: Login) -> str:
    data = json.loads(login)
    try:
        response = httpx2.post(
            TOKEN_URL,
            json={
                "client_id": "app_EMoamEEZ73f0CkXaXp7hrann",
                "grant_type": "refresh_token",
                "refresh_token": auth.tokens.refresh_token,
            },
            timeout=45,
        )
        response.raise_for_status()
        refreshed = Refresh.model_validate_json(response.content)
    except httpx2.HTTPError, ValidationError:
        raise ValueError("Could not refresh Codex login") from None
    data["tokens"].update(refreshed.model_dump(exclude_none=True))
    data["last_refresh"] = datetime.now(UTC).isoformat()
    return json.dumps(data)


@contextmanager
def login_lock(path: Path) -> Generator[None]:
    deadline = time.monotonic() + LOCK_TIMEOUT
    with open(path.with_name("auth.lock"), "a", opener=nofollow) as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise ValueError("Timed out waiting for Codex login") from None
                time.sleep(0.05)
        yield


def generation(login: str) -> str:
    return hashlib.sha256(login.encode()).hexdigest()


def refresh_session(path: Path, expected: str) -> None:
    with login_lock(path):
        current = read_session_file(path)
        # Another session or a new launch may already have rotated this login.
        auth = parse_login(current)
        if generation(current) == expected or auth.needs_refresh():
            updated = refresh_login(current, auth)
            publish(path, updated, durable=True)


def login_file(root: Path, login: str, *, prepare: bool = False) -> Path:
    # A replacement login must not reset a refreshed login still used by a session.
    key = generation(login)
    path = root / "codex" / key / "auth.json"
    if not prepare:
        return path
    if path.parent.resolve() != path.parent:
        raise ValueError("Invalid Codex login directory")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with login_lock(path):
        existing = path.exists()
        current = read_session_file(path) if existing else login
        auth = parse_login(current)
        if auth.needs_refresh():
            publish(path, refresh_login(current, auth), durable=True)
        elif not existing:
            publish(path, current)
    return path
