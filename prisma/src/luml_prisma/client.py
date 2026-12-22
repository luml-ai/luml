import argparse
import asyncio
import getpass
import json
import logging
import math
import os
import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Self
from uuid import UUID

import httpx2

from luml_prisma.gateway import listen
from luml_prisma.harness import MockHarness
from luml_prisma.memory import recover_memory
from luml_prisma.messages import MessageQueue, check_response
from luml_prisma.updates import remember_release, resume_release

logger = logging.getLogger(__name__)
ANOTHER_AGENT = (
    "This data directory holds another agent. "
    "Use a separate data directory for each agent and platform"
)


@dataclass(frozen=True)
class Identity:
    platform_url: str
    key: str = field(repr=False)
    agent_id: UUID | None = None

    def __post_init__(self) -> None:
        url = httpx2.URL(self.platform_url)
        local = url.host in {"localhost", "127.0.0.1", "::1"}
        if (
            not url.host
            or url.userinfo
            or url.query
            or url.fragment
            or not (url.scheme == "https" or (local and url.scheme == "http"))
        ):
            raise ValueError("Use an HTTPS platform URL or a local HTTP server")
        if not re.fullmatch(r"pair_[A-Za-z0-9_-]+", self.key):
            raise ValueError("Invalid pairing key")

    @classmethod
    def load(cls, path: Path) -> Self | None:
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            return None
        if not isinstance(data, dict) or not all(
            isinstance(data.get(name), str) for name in ("platform_url", "key")
        ):
            raise ValueError("Invalid stored agent identity")
        agent_id = data.get("agent_id")
        if agent_id is not None and not isinstance(agent_id, str):
            raise ValueError("Invalid stored agent identity")
        return cls(
            data["platform_url"],
            data["key"],
            None if agent_id is None else UUID(agent_id),
        )

    def same_agent(self, other: "Identity") -> bool:
        return self.platform_url == other.platform_url and (
            self.key == other.key
            or (self.agent_id is not None and self.agent_id == other.agent_id)
        )

    def save(self, path: Path) -> None:
        saved = self.load(path)
        if saved == self:
            return
        # Publish a complete, owner-only file and replace only this agent's own key.
        with NamedTemporaryFile(mode="w", dir=path.parent, delete_on_close=False) as f:
            json.dump(
                {
                    "platform_url": self.platform_url,
                    "key": self.key,
                    "agent_id": None if self.agent_id is None else str(self.agent_id),
                },
                f,
            )
            f.close()
            if saved is None:
                try:
                    os.link(f.name, path)
                    return
                except FileExistsError:
                    saved = self.load(path)
            if saved is None or not saved.same_agent(self):
                raise ValueError(ANOTHER_AGENT)
            os.replace(f.name, path)


@dataclass(frozen=True)
class WorkAccess:
    """The token of one piece of work and the orbit it acts in."""

    platform_url: str
    token: str = field(repr=False)
    organization_id: UUID
    orbit_id: UUID

    def orbit_client(self) -> httpx2.AsyncClient:
        """Open an HTTP client for the ordinary orbit API within this work."""
        base = httpx2.URL(
            f"{self.platform_url.rstrip('/')}/v1/organizations/"
            f"{self.organization_id}/orbits/{self.orbit_id}"
        )

        async def authenticate(request: httpx2.Request) -> None:
            if request.url.origin != base.origin or not (
                request.url.path == base.path
                or request.url.path.startswith(base.path + "/")
            ):
                raise ValueError("Work requests must stay in the assigned orbit")
            request.headers["Authorization"] = f"Bearer {self.token}"

        return httpx2.AsyncClient(
            base_url=base,
            event_hooks={"request": [authenticate]},
            trust_env=base.scheme == "https",
        )


async def fetch_work_access(
    client: httpx2.AsyncClient, platform_url: str, work_id: UUID
) -> WorkAccess:
    """Fetch a new token for a piece of work; the previous token stops working."""
    response = await client.post(
        f"{platform_url.rstrip('/')}/agents/v1/work/{work_id}/token"
    )
    check_response(response)
    body = response.json()
    token = body["token"]
    if not isinstance(token, str) or not re.fullmatch(r"work_[A-Za-z0-9_-]+", token):
        raise ValueError("Invalid work token")
    return WorkAccess(
        platform_url,
        token,
        UUID(str(body["organization_id"])),
        UUID(str(body["orbit_id"])),
    )


def work_opener(
    client: httpx2.AsyncClient, platform_url: str
) -> Callable[[UUID], Awaitable[WorkAccess]]:
    # A closure keeps the key-authenticated client out of what the harness can read
    # plainly; real isolation needs the harness in its own process.
    async def open_work(work_id: UUID) -> WorkAccess:
        return await fetch_work_access(client, platform_url, work_id)

    return open_work


def _agent_id(response: httpx2.Response) -> UUID | None:
    try:
        return UUID(response.json()["id"])
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


async def pair(
    client: httpx2.AsyncClient, harness: MockHarness, identity: Identity, path: Path
) -> Identity:
    saved = Identity.load(path)
    if saved and saved.agent_id and saved.key != identity.key:
        # A key of another agent that is already paired is refused before the pair
        # call would overwrite that agent's declaration.
        current = await client.get("setup")
        if current.status_code == 200 and _agent_id(current) != saved.agent_id:
            raise ValueError(ANOTHER_AGENT)
    response = await client.post("pair", json=harness.declaration())
    check_response(response)
    paired = replace(identity, agent_id=_agent_id(response))
    paired.save(path)
    return paired


async def run(
    client: httpx2.AsyncClient,
    harness: MockHarness,
    identity: Identity,
    path: Path,
    poll_interval: float = 30,
    connected_poll_interval: float = 600,
) -> None:
    if not all(
        math.isfinite(interval) and interval > 0
        for interval in (poll_interval, connected_poll_interval)
    ):
        raise ValueError("Poll interval must be positive and finite")
    recover_memory(harness.memory)
    harness.memory.mkdir(mode=0o700, parents=True, exist_ok=True)
    queue = MessageQueue(client, harness, poll_interval)
    wake = asyncio.Event()
    refresh = asyncio.Event()
    connected = asyncio.Event()
    paired = False
    gateway: asyncio.Task[None] | None = None

    def replaced() -> None:
        # Disarm the staged release's watchdog without marking startup successful.
        os.environ.pop("LUML_PRISMA_STARTING", None)
        queue.replaced = True

    try:
        async with asyncio.TaskGroup() as tasks:
            while not queue.replaced:
                wake.clear()
                wait = poll_interval
                try:
                    if not paired:
                        identity = await pair(client, harness, identity, path)
                        harness.open_work = work_opener(client, identity.platform_url)
                        refresh.set()
                        logger.info("Paired with the platform")
                    if gateway is None:
                        gateway = tasks.create_task(
                            listen(client, wake, refresh, connected, replaced)
                        )
                    if refresh.is_set():
                        refresh.clear()
                        await queue.fetch_setup()
                    requested = await queue.poll(tasks)
                    if not paired and not queue.replaced:
                        remember_release(path.parent)
                        paired = True
                    # The socket wakes the client for new work and when it drops.
                    interval = (
                        connected_poll_interval if connected.is_set() else poll_interval
                    )
                    wait = min(interval, requested)
                except (httpx2.HTTPStatusError, httpx2.TransportError):
                    paired = False
                    logger.warning("Platform unavailable. Retrying.")
                queue.planned_wait = wait
                with suppress(TimeoutError):
                    await asyncio.wait_for(wake.wait(), timeout=wait)
            logger.warning(
                "Another client took over this agent. Pausing until restart."
            )
            # Exiting would let a container restart policy evict the replacement.
            await asyncio.Future[None]()
    except* (ValueError, OSError) as errors:
        raise errors.exceptions[0] from None


async def start(
    identity: Identity,
    path: Path,
    harness: MockHarness,
    poll_interval: float,
    connected_poll_interval: float = 600,
) -> None:
    async with httpx2.AsyncClient(
        base_url=f"{identity.platform_url.rstrip('/')}/pct/v1/",
        headers={"Authorization": f"Bearer {identity.key}"},
        trust_env=httpx2.URL(identity.platform_url).scheme == "https",
    ) as client:
        await run(
            client, harness, identity, path, poll_interval, connected_poll_interval
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Start a Prisma agent with the mock harness. On first start, "
        "enter the pairing key or set LUML_PRISMA_PAIRING_KEY."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path.home() / ".luml/prisma/client",
        help="Directory for this agent's identity and memory",
    )
    parser.add_argument(
        "--platform-url", help="Platform base URL (default: https://api.luml.ai)"
    )
    parser.add_argument(
        "--harness-name", default="mock", help="Reported mock harness name"
    )
    parser.add_argument(
        "--capabilities",
        default='{"update": {"version": 1}, "memory": {"version": 1}, '
        '"skills": {"version": 1}, "secrets": {"version": 1}}',
        help="JSON object of versioned capabilities",
    )
    parser.add_argument(
        "--poll-interval", type=float, default=30, help="Seconds between fallback polls"
    )
    parser.add_argument(
        "--connected-poll-interval",
        type=float,
        default=600,
        help="Seconds between polls while the wake-up gateway is connected",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # HTTP request logs would expose signed bucket URLs.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    try:
        resume_release(args.data_dir)
        capabilities = json.loads(args.capabilities)
        if not isinstance(capabilities, dict) or not all(
            isinstance(details, dict) for details in capabilities.values()
        ):
            raise ValueError("Capabilities must be a JSON object of declarations")
        path = args.data_dir / "identity.json"
        saved = Identity.load(path)
        key = os.environ.get("LUML_PRISMA_PAIRING_KEY") or (
            saved.key if saved else None
        )
        platform = args.platform_url or (
            saved.platform_url if saved else "https://api.luml.ai"
        )
        identity = Identity(
            platform.rstrip("/"), key or getpass.getpass("Pairing key: ")
        )
        # A new key for the saved agent (after Re-pair) is checked when it pairs.
        if saved and (
            saved.platform_url != identity.platform_url
            or (saved.key != identity.key and saved.agent_id is None)
        ):
            raise ValueError(ANOTHER_AGENT)
        args.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        harness = MockHarness(args.harness_name, capabilities, args.data_dir / "memory")
        asyncio.run(
            start(
                identity,
                path,
                harness,
                args.poll_interval,
                args.connected_poll_interval,
            )
        )
    except KeyboardInterrupt:
        # An operator interrupt should exit even before the first poll.
        os.environ.pop("LUML_PRISMA_STARTING", None)
        return
    except (ValueError, EOFError, OSError, httpx2.InvalidURL) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
