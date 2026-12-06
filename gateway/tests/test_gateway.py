from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import jwt
import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocketDisconnect

from luml_agent_gateway.app import create_app

SECRET = "shared-platform-secret-for-gateway-tests"
PLATFORM = {"Authorization": f"Bearer {SECRET}"}
AGENT = UUID(int=1)
OTHER = UUID(int=2)
OFFLINE = UUID(int=3)
ORGANIZATION = UUID(int=100)
PAIRING = "1" * 64


def claims(agent_id: UUID = AGENT) -> dict[str, object]:
    return {
        "aud": "luml-agent-gateway",
        "sub": str(agent_id),
        "org": str(ORGANIZATION if agent_id == AGENT else UUID(int=200)),
        "pairing": PAIRING,
        "iss": "https://platform.example",
        "exp": datetime.now(UTC) + timedelta(minutes=5),
    }


def agent_headers(agent_id: UUID = AGENT) -> dict[str, str]:
    token = jwt.encode(claims(agent_id), SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


def wake_url(agent_id: UUID) -> str:
    return f"/agents/{agent_id}/wake?pairing={PAIRING}"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("AGENT_GATEWAY_SECRET", SECRET)
    monkeypatch.setattr("luml_agent_gateway.app._identity_active", AsyncMock(return_value=True))
    with TestClient(create_app()) as api:
        yield api


@pytest.mark.parametrize("secret", [None, "", "x" * 31, "ß" * 32, " " * 32])
def test_invalid_secret(monkeypatch: pytest.MonkeyPatch, secret: str | None) -> None:
    if secret is None:
        monkeypatch.delenv("AGENT_GATEWAY_SECRET", raising=False)
    else:
        monkeypatch.setenv("AGENT_GATEWAY_SECRET", secret)
    with pytest.raises(ValueError, match="AGENT_GATEWAY_SECRET"):
        create_app()


@pytest.mark.parametrize(
    ("claim", "value"),
    [
        ("aud", "luml-api"),
        ("aud", None),
        ("sub", None),
        ("sub", "invalid-uuid"),
        ("org", None),
        ("org", "invalid-uuid"),
        ("pairing", None),
        ("pairing", {}),
        ("iss", None),
        ("exp", None),
        ("exp", 1),
        ("exp", {}),
    ],
)
def test_refuses_bad_handshake_claims(client: TestClient, claim: str, value: object) -> None:
    payload = claims()
    if value is None:
        del payload[claim]
    else:
        payload[claim] = value
    header = {"Authorization": f"Bearer {jwt.encode(payload, SECRET, algorithm='HS256')}"}
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/connect", headers=header):
        pytest.fail("invalid claims admitted an agent")


@pytest.mark.parametrize(
    ("key", "algorithm"),
    [(None, "none"), ("another-gateway-with-a-different-secret-key", "HS256")],
)
def test_refuses_untrusted_handshake(client: TestClient, key: str | None, algorithm: str) -> None:
    token = jwt.encode(claims(), key, algorithm=algorithm)
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/connect", headers={"Authorization": f"Bearer {token}"}),
    ):
        pytest.fail("an untrusted token admitted an agent")


def test_platform_secret_cannot_open_an_agent_socket(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/connect", headers=PLATFORM):
        pytest.fail("platform secret admitted an agent")


def test_platform_controls_require_server_credentials(client: TestClient) -> None:
    for headers in ({}, agent_headers(), {"Authorization": f"Basic {SECRET}"}):
        assert client.post(wake_url(AGENT), headers=headers).status_code == 401
        assert client.post(f"/agents/{AGENT}/disconnect", headers=headers).status_code == 401
        assert client.post("/presence", headers=headers, json=[str(AGENT)]).status_code == 401
        url = f"/organizations/{ORGANIZATION}/disconnect"
        assert client.post(url, headers=headers).status_code == 401


def test_disconnect_only_closes_sockets_in_the_deleted_organization(client: TestClient) -> None:
    with (
        client.websocket_connect("/connect", headers=agent_headers()) as first,
        client.websocket_connect("/connect", headers=agent_headers()) as second,
        client.websocket_connect("/connect", headers=agent_headers(OTHER)) as other,
    ):
        url = f"/organizations/{ORGANIZATION}/disconnect"
        assert client.post(url, headers=PLATFORM).status_code == 204
        for socket in (first, second):
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_text()
            assert closed.value.code == 1008
        assert client.post(wake_url(OTHER), headers=PLATFORM).status_code == 204
        assert other.receive_text() == "wake"


def test_socket_loses_presence_when_deletion_notification_is_missed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "luml_agent_gateway.app._identity_active", AsyncMock(side_effect=[True, False])
    )
    monkeypatch.setattr("luml_agent_gateway.app.IDENTITY_RECHECK_SECONDS", 0)
    with client.websocket_connect("/connect", headers=agent_headers()) as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()
        assert closed.value.code == 1008
    assert client.post("/presence", headers=PLATFORM, json=[str(AGENT)]).json() == []


def test_agent_disconnect_and_replacement_pairing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = AsyncMock(return_value=True)
    monkeypatch.setattr("luml_agent_gateway.app._identity_active", check)
    with (
        client.websocket_connect("/connect", headers=agent_headers(OTHER)) as other,
        client.websocket_connect("/connect", headers=agent_headers()) as old,
    ):
        check.assert_awaited_with("https://platform.example", AGENT, PAIRING, SECRET)
        assert client.post(f"/agents/{AGENT}/disconnect", headers=PLATFORM).status_code == 204
        with pytest.raises(WebSocketDisconnect) as closed:
            old.receive_text()
        assert closed.value.code == 1008
        assert client.post(wake_url(OTHER), headers=PLATFORM).status_code == 204
        assert other.receive_text() == "wake"

        replacement = "2" * 64
        check.side_effect = lambda issuer, agent_id, pairing, key: pairing == replacement
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect("/connect", headers=agent_headers()),
        ):
            pytest.fail("the old pairing was accepted")
        token = jwt.encode({**claims(), "pairing": replacement}, SECRET, algorithm="HS256")
        with client.websocket_connect("/connect", headers={"Authorization": f"Bearer {token}"}):
            assert client.post("/presence", headers=PLATFORM, json=[str(AGENT)]).json() == [
                str(AGENT)
            ]


def test_only_requested_agents_receive_wakes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent_to: list[str] = []
    send_text = WebSocket.send_text

    async def record_send(socket: WebSocket, data: str) -> None:
        sent_to.append(socket.headers["authorization"])
        await send_text(socket, data)

    monkeypatch.setattr(WebSocket, "send_text", record_send)
    first, other = agent_headers(), agent_headers(OTHER)
    with (
        client.websocket_connect("/connect", headers=first) as receiving,
        client.websocket_connect("/connect", headers=other),
    ):
        presence = client.post("/presence", json=[str(OFFLINE), str(AGENT)], headers=PLATFORM)
        assert presence.json() == [str(AGENT)]
        assert client.post(wake_url(OFFLINE), headers=PLATFORM).status_code == 204
        assert client.post(wake_url(AGENT), headers=PLATFORM).status_code == 204
        assert receiving.receive_text() == "wake"
    assert sent_to == [first["Authorization"]]


def test_reconnect_keeps_both_sockets_until_each_disconnects(client: TestClient) -> None:
    url = wake_url(AGENT)
    headers = agent_headers()
    with client.websocket_connect("/connect", headers=headers) as first:
        with client.websocket_connect("/connect", headers=headers) as second:
            assert client.post(url, headers=PLATFORM).status_code == 204
            assert first.receive_text() == second.receive_text() == "wake"
        assert client.post("/presence", json=[str(AGENT)], headers=PLATFORM).json() == [str(AGENT)]
        assert client.post(url, headers=PLATFORM).status_code == 204
        assert first.receive_text() == "wake"
    assert client.post("/presence", json=[str(AGENT)], headers=PLATFORM).json() == []
    response = client.post(url, headers=PLATFORM)
    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.parametrize("body", [["bad-uuid"], {"ids": []}, None])
def test_presence_requires_an_array_of_agent_ids(client: TestClient, body: object) -> None:
    assert client.post("/presence", json=body, headers=PLATFORM).status_code == 422
