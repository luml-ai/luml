import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID

import httpx2
import jwt
from pydantic import BaseModel, TypeAdapter, ValidationError

from luml.settings import config

logger = logging.getLogger(__name__)
_presence = TypeAdapter(list[UUID])


class GatewayConnection(BaseModel):
    url: str
    token: str


def pairing_fingerprint(key_hash: str) -> str:
    return sha256(key_hash.encode("ascii")).hexdigest()


def gateway_connection(
    agent_id: UUID, organization_id: UUID, key_hash: str
) -> GatewayConnection | None:
    if not config.AGENT_GATEWAY_URL or not config.AGENT_GATEWAY_SECRET:
        return None
    url = httpx2.URL(config.AGENT_GATEWAY_URL.rstrip("/") + "/connect")
    token = jwt.encode(
        {
            "sub": str(agent_id),
            "org": str(organization_id),
            "pairing": pairing_fingerprint(key_hash),
            "iss": config.API_URL,
            "aud": "luml-agent-gateway",
            "exp": datetime.now(UTC) + timedelta(minutes=2),
        },
        config.AGENT_GATEWAY_SECRET.get_secret_value(),
        algorithm="HS256",
    )
    scheme = "wss" if url.scheme == "https" else "ws"
    return GatewayConnection(url=str(url.copy_with(scheme=scheme)), token=token)


async def _gateway_request(
    path: str,
    agent_ids: list[str] | dict[str, str] | None = None,
    *,
    pairing: str | None = None,
) -> httpx2.Response | None:
    if not config.AGENT_GATEWAY_URL or not config.AGENT_GATEWAY_SECRET:
        return None
    secret = config.AGENT_GATEWAY_SECRET.get_secret_value()
    try:
        remote_tls = httpx2.URL(config.AGENT_GATEWAY_URL).scheme == "https"
        async with httpx2.AsyncClient(timeout=2, trust_env=remote_tls) as client:
            response = await client.post(
                config.AGENT_GATEWAY_URL.rstrip("/") + path,
                params={"pairing": pairing} if pairing is not None else None,
                headers={"Authorization": f"Bearer {secret}"},
                json=agent_ids,
            )
            response.raise_for_status()
            return response
    except httpx2.HTTPError:
        logger.warning("Agent gateway unavailable")
        return None


async def wake_agent(agent_id: UUID, key_hash: str) -> None:
    await _gateway_request(
        f"/agents/{agent_id}/wake", pairing=pairing_fingerprint(key_hash)
    )


async def disconnect_agent(agent_id: UUID, key_hash: str | None = None) -> None:
    await _gateway_request(
        f"/agents/{agent_id}/disconnect",
        pairing=pairing_fingerprint(key_hash) if key_hash is not None else None,
    )


async def disconnect_organization(organization_id: UUID) -> None:
    await _gateway_request(f"/organizations/{organization_id}/disconnect")


async def connected_agents(agent_ids: list[UUID] | dict[UUID, str]) -> set[UUID]:
    if not agent_ids:
        return set()
    requested = (
        {str(k): v for k, v in agent_ids.items()}
        if isinstance(agent_ids, dict)
        else [str(i) for i in agent_ids]
    )
    response = await _gateway_request("/presence", requested)
    if response is not None:
        try:
            return set(agent_ids).intersection(
                _presence.validate_json(response.content)
            )
        except ValidationError:
            logger.warning("Invalid agent gateway presence response")
    return set()
