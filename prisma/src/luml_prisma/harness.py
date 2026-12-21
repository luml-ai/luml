from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from luml_prisma.updates import WorkGate
from luml_prisma.version import __version__

if TYPE_CHECKING:
    from luml_prisma.client import WorkAccess


@dataclass
class MockHarness:
    name: str
    capabilities: dict[str, dict[str, object]]
    memory: Path
    # The harness gets the token of its work through this, never the agent's key.
    open_work: "Callable[[UUID], Awaitable[WorkAccess]] | None" = field(
        default=None, init=False, repr=False, compare=False
    )
    setup: dict[str, object] = field(default_factory=dict, init=False)
    # What the client handed over: the skill folders by name, and the secrets.
    skills: dict[str, Path] = field(default_factory=dict, init=False)
    secrets: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    work: WorkGate = field(
        default_factory=WorkGate, init=False, repr=False, compare=False
    )
    # Handlers that take work.memory themselves while a worker has it mounted.
    manages_memory: set[str] = field(
        default_factory=set, init=False, repr=False, compare=False
    )

    def declaration(self) -> dict[str, object]:
        return {
            "harness": self.name,
            "llm": None,
            "client_version": __version__,
            "capabilities": self.capabilities,
        }
