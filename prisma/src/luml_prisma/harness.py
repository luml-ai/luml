from dataclasses import dataclass
from pathlib import Path

from luml_prisma.version import __version__


@dataclass
class MockHarness:
    name: str
    capabilities: dict[str, dict[str, object]]
    memory: Path

    def declaration(self) -> dict[str, object]:
        return {
            "harness": self.name,
            "llm": None,
            "client_version": __version__,
            "capabilities": self.capabilities,
        }
