import argparse
import getpass
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Self

import httpx2

from luml_prisma.harness import MockHarness

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Identity:
    platform_url: str
    key: str = field(repr=False)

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
        return cls(data["platform_url"], data["key"])

    def save(self, path: Path) -> None:
        if self.load(path) == self:
            return
        # Publish a complete, owner-only file without replacing another agent's key.
        with NamedTemporaryFile(mode="w", dir=path.parent, delete_on_close=False) as f:
            json.dump({"platform_url": self.platform_url, "key": self.key}, f)
            f.close()
            try:
                os.link(f.name, path)
            except FileExistsError:
                if self.load(path) != self:
                    raise ValueError(
                        "This directory already holds another agent"
                    ) from None


def run(
    client: httpx2.Client, harness: MockHarness, identity: Identity, path: Path
) -> None:
    harness.memory.mkdir(mode=0o700, parents=True, exist_ok=True)
    connected = False
    while True:
        try:
            if not connected:
                response = client.post("pair", json=harness.declaration())
                response.raise_for_status()
                identity.save(path)
                connected = True
                logger.info("Paired with the platform")
            client.post("poll").raise_for_status()
        except httpx2.HTTPStatusError as exc:
            code = exc.response.status_code
            if code < 500 and code not in {408, 429}:
                raise ValueError(
                    f"Platform refused the agent request (HTTP {code})"
                ) from None
            connected = False
        except httpx2.TransportError:
            connected = False
        if not connected:
            logger.warning("Platform unavailable. Retrying in 30 seconds.")
        time.sleep(30)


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
        "--capabilities", default="{}", help="JSON object of versioned capabilities"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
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
        if saved and saved != identity:
            raise ValueError(
                "Use a separate data directory for each agent and platform"
            )
        args.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        harness = MockHarness(args.harness_name, capabilities, args.data_dir / "memory")
        with httpx2.Client(
            base_url=f"{identity.platform_url}/agents/v1/",
            headers={"Authorization": f"Bearer {identity.key}"},
            trust_env=httpx2.URL(identity.platform_url).scheme == "https",
        ) as client:
            run(client, harness, identity, path)
    except KeyboardInterrupt:
        return
    except (ValueError, EOFError, OSError, httpx2.InvalidURL) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
