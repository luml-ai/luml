"""A missing or rejected LUML API key is never answered as 401.

A 401 from Flow means its own session token was refused, and the web UI
answers it by asking for that token. A LUML key problem is a 422 with a code
the UI maps to the API key dialog instead.
"""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import httpx2
import pytest
from fastapi.testclient import TestClient
from luml_api._exceptions import AuthenticationError
from lumlflow.handlers.auth import AuthHandler
from lumlflow.handlers.luml.artifacts import ArtifactHandler
from lumlflow.infra.exceptions import LUML_API_KEY_INVALID, LUML_API_KEY_MISSING
from lumlflow.infra.progress_store import ProgressStore
from lumlflow.schemas.auth import ApiKeyCredentials
from lumlflow.schemas.luml import ArtifactIn, UploadFileForm
from lumlflow.service import AppService


class _AnsweringClient:
    def __init__(self, status: int) -> None:
        self._status = status

    def __enter__(self) -> "_AnsweringClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def get(self, url: str, *args: Any, **kwargs: Any) -> httpx2.Response:
        return httpx2.Response(self._status, request=httpx2.Request("GET", url))


def _rejected() -> AuthenticationError:
    url = "https://luml.invalid/v1/users/me/organizations"
    response = httpx2.Response(401, request=httpx2.Request("GET", url))
    return AuthenticationError("Invalid API key", response=response, body=None)


@pytest.fixture()
def client() -> TestClient:
    return TestClient(AppService())


@pytest.fixture()
def session(client: TestClient) -> dict[str, str]:
    return {"Authorization": f"Bearer {client.app.state.session_token}"}


def _stored_key(api_key: str | None):
    return patch.object(
        AuthHandler,
        "get_stored_credentials",
        return_value=ApiKeyCredentials(api_key=api_key),
    )


@pytest.mark.parametrize("luml_status", [401, 403])
def test_rejected_key_on_save_is_422_with_a_code(
    client: TestClient,
    session: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    luml_status: int,
) -> None:
    monkeypatch.setattr(httpx2, "Client", lambda *a, **k: _AnsweringClient(luml_status))
    with patch.object(AuthHandler, "save_credentials") as save:
        response = client.post(
            "/api/auth/api-key", json={"api_key": "dfs_fake"}, headers=session
        )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == LUML_API_KEY_INVALID
    save.assert_not_called()


def test_valid_key_on_save_is_stored(
    client: TestClient, session: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(httpx2, "Client", lambda *a, **k: _AnsweringClient(204))
    with patch.object(AuthHandler, "save_credentials") as save:
        response = client.post(
            "/api/auth/api-key", json={"api_key": "dfs_fake"}, headers=session
        )
    assert response.status_code == 200
    save.assert_called_once_with("dfs_fake")


def test_missing_session_token_is_still_401(client: TestClient) -> None:
    response = client.post("/api/auth/api-key", json={"api_key": "dfs_fake"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or missing Flow session token"


def test_listing_without_a_key_is_422_missing(
    client: TestClient, session: dict[str, str]
) -> None:
    with _stored_key(None):
        response = client.get("/api/luml/organizations", headers=session)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == LUML_API_KEY_MISSING


@pytest.mark.parametrize("on", ["client", "call"])
def test_listing_with_a_rejected_key_is_422_invalid(
    client: TestClient, session: dict[str, str], on: str
) -> None:
    luml = MagicMock()
    luml.organizations.list.side_effect = _rejected()
    creates = {"side_effect": _rejected()} if on == "client" else {"return_value": luml}
    with (
        _stored_key("dfs_fake"),
        patch("lumlflow.handlers.luml.base_luml.LumlClient", **creates),
    ):
        response = client.get("/api/luml/organizations", headers=session)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == LUML_API_KEY_INVALID


def _upload_form(tmp_path: Path) -> UploadFileForm:
    bundle = tmp_path / "model.luml"
    bundle.write_bytes(b"model")
    return UploadFileForm(
        file_path=str(bundle),
        organization_id="org",
        orbit_id="orbit",
        collection_id="collection",
        artifact=ArtifactIn(name="model"),
    )


def test_rejected_key_during_upload_reports_the_code(tmp_path: Path) -> None:
    store = ProgressStore()
    store.create("job")
    luml = MagicMock()
    luml.artifacts.upload.side_effect = _rejected()
    handler = ArtifactHandler(progress_store=store)
    with patch.object(ArtifactHandler, "_get_luml_client", return_value=luml):
        handler.upload_file(_upload_form(tmp_path), "job")
    job = store.get("job")
    assert job is not None
    assert job.status == "error"
    assert job.error_code == LUML_API_KEY_INVALID
    assert '"code": "luml-api-key-invalid"' in job.to_json()


def test_missing_key_during_upload_reports_the_code(tmp_path: Path) -> None:
    store = ProgressStore()
    store.create("job")
    with _stored_key(None):
        ArtifactHandler(progress_store=store).upload_file(_upload_form(tmp_path), "job")
    job = store.get("job")
    assert job is not None
    assert job.error_code == LUML_API_KEY_MISSING


def test_other_upload_failures_carry_no_code(tmp_path: Path) -> None:
    store = ProgressStore()
    store.create("job")
    luml = MagicMock()
    luml.artifacts.upload.side_effect = RuntimeError("bucket refused")
    with patch.object(ArtifactHandler, "_get_luml_client", return_value=luml):
        ArtifactHandler(progress_store=store).upload_file(_upload_form(tmp_path), "job")
    job = store.get("job")
    assert job is not None
    assert job.error_code is None
    assert job.to_json() == '{"type": "error", "message": "bucket refused"}'
