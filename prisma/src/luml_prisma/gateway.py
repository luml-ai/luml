import asyncio
import logging
import random
from collections.abc import Callable

import httpx2
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

logger = logging.getLogger(__name__)
FIRST_RECONNECT_SECONDS = 1.0
MAX_RECONNECT_SECONDS = 60.0
REPLACED = 4001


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
    connected: asyncio.Event,
    replaced: Callable[[], None],
) -> None:
    delay = FIRST_RECONNECT_SECONDS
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
                    connected.set()
                    wake.set()
                    delay = FIRST_RECONNECT_SECONDS
                    try:
                        async for frame in socket:
                            if frame == "wake":
                                wake.set()
                    except ConnectionClosed as error:
                        if error.rcvd is None or error.rcvd.code != REPLACED:
                            raise
                        replaced()
                        return
                    finally:
                        connected.clear()
                        wake.set()
        except Exception:
            logger.warning("Wake-up gateway unavailable. Continuing to poll.")
        # Full jitter spreads the reconnects of all clients after a gateway restart.
        await asyncio.sleep(random.uniform(0, delay))
        delay = min(delay * 2, MAX_RECONNECT_SECONDS)
