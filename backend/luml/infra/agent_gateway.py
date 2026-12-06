import logging
from datetime import UTC, datetime, timedelta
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


def gateway_connection(
    agent_id: UUID, organization_id: UUID
) -> GatewayConnection | None:
    if not config.AGENT_GATEWAY_URL or not config.AGENT_GATEWAY_SECRET:
        return None
    url = httpx2.URL(config.AGENT_GATEWAY_URL.rstrip("/") + "/connect")
    token = jwt.encode(
        {
            "sub": str(agent_id),
            "org": str(organization_id),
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
    path: str, agent_ids: list[str] | None = None
) -> httpx2.Response | None:
    if not config.AGENT_GATEWAY_URL or not config.AGENT_GATEWAY_SECRET:
        return None
    secret = config.AGENT_GATEWAY_SECRET.get_secret_value()
    try:
        remote_tls = httpx2.URL(config.AGENT_GATEWAY_URL).scheme == "https"
        async with httpx2.AsyncClient(timeout=2, trust_env=remote_tls) as client:
            response = await client.post(
                config.AGENT_GATEWAY_URL.rstrip("/") + path,
                headers={"Authorization": f"Bearer {secret}"},
                json=agent_ids,
            )
            response.raise_for_status()
            return response
    except httpx2.HTTPError:
        logger.warning("Agent gateway unavailable")
        return None


async def wake_agent(agent_id: UUID) -> None:
    await _gateway_request(f"/agents/{agent_id}/wake")


async def disconnect_organization(organization_id: UUID) -> None:
    await _gateway_request(f"/organizations/{organization_id}/disconnect")


async def connected_agents(agent_ids: list[UUID]) -> set[UUID]:
    if not agent_ids:
        return set()
    response = await _gateway_request("/presence", [str(i) for i in agent_ids])
    if response is not None:
        try:
            return set(agent_ids).intersection(
                _presence.validate_json(response.content)
            )
        except ValidationError:
            logger.warning("Invalid agent gateway presence response")
    return set()
