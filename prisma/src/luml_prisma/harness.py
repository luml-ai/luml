from dataclasses import dataclass, field
from pathlib import Path

from luml_prisma.version import __version__


@dataclass
class MockHarness:
    name: str
    capabilities: dict[str, dict[str, object]]
    memory: Path
    setup: dict[str, object] = field(default_factory=dict, init=False)

    def declaration(self) -> dict[str, object]:
        return {
            "harness": self.name,
            "llm": None,
            "client_version": __version__,
            "capabilities": self.capabilities,
        }
