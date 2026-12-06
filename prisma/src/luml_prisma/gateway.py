import asyncio
import logging

import httpx2
from websockets.asyncio.client import connect

logger = logging.getLogger(__name__)


def gateway_grant(data: object, platform_authorization: str | None) -> tuple[str, str]:
    if not isinstance(data, dict):
        raise ValueError("Invalid gateway grant")
    url = data.get("url")
    token = data.get("token")
    if not isinstance(url, str) or not isinstance(token, str):
        raise ValueError("Invalid gateway grant")
    target = httpx2.URL(url)
    loopback = target.host in {"localhost", "127.0.0.1", "::1"}
    if (
        not target.host
        or target.userinfo
        or target.fragment
        or not (target.scheme == "wss" or (target.scheme == "ws" and loopback))
    ):
        raise ValueError("Use a secure gateway URL or a loopback WebSocket")
    if (
        not token
        or not token.isascii()
        or not token.isprintable()
        or " " in token
        or f"Bearer {token}" == platform_authorization
    ):
        raise ValueError("Invalid gateway credential")
    return url, token


async def listen(
    client: httpx2.AsyncClient,
    wake: asyncio.Event,
    reconnect: asyncio.Event,
    interval: float,
) -> None:
    while True:
        try:
            response = await client.get("gateway")
            response.raise_for_status()
            if response.status_code != 204:
                url, token = gateway_grant(
                    response.json(), client.headers.get("Authorization")
                )
                async with connect(
                    url,
                    additional_headers={"Authorization": f"Bearer {token}"},
                    proxy=None if httpx2.URL(url).scheme == "ws" else True,
                ) as socket:
                    reconnect.set()
                    wake.set()
                    async for frame in socket:
                        if frame == "wake":
                            wake.set()
        except Exception:
            logger.warning("Wake-up gateway unavailable. Continuing to poll.")
        await asyncio.sleep(interval)
