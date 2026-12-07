from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from luml_prisma.updates import WorkGate
from luml_prisma.version import __version__

if TYPE_CHECKING:
    from luml_prisma.client import Identity


@dataclass
class MockHarness:
    name: str
    capabilities: dict[str, dict[str, object]]
    memory: Path
    identity: "Identity | None" = field(default=None, init=False, repr=False)
    setup: dict[str, object] = field(default_factory=dict, init=False)
    work: WorkGate = field(
        default_factory=WorkGate, init=False, repr=False, compare=False
    )

    def declaration(self) -> dict[str, object]:
        return {
            "harness": self.name,
            "llm": None,
            "client_version": __version__,
            "capabilities": self.capabilities,
        }
