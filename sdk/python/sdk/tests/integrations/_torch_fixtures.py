from pathlib import Path
from types import ModuleType

import pytest

from tests.conftest import LocalProject


@pytest.fixture
def torch_project(local_project: LocalProject) -> LocalProject:
    local_project.write(
        {
            "local_torch.py": (
                "import torch\n"
                "from torch import nn\n"
                "class LocalModel(nn.Module):\n"
                "    def __init__(self):\n"
                "        super().__init__()\n"
                "        self.weight = nn.Parameter(torch.tensor([2., 3.]))\n"
                "        self.tied = self.weight\n"
                "        self.plain = torch.tensor([1., 2.])\n"
                "        self.nested = {'values': [torch.tensor([3., 4.])]}\n"
                "        self.register_buffer('offset', torch.tensor([4., 5.]))\n"
                "        self.dropout = nn.Dropout()\n"
                "    def forward(self, x):\n"
                "        return x * self.weight + self.plain + "
                "self.nested['values'][0] + self.offset\n"
            ),
            "training.py": (
                "import torch\n"
                "class ScriptModel(torch.nn.Module):\n"
                "    def forward(self, x):\n"
                "        return x * 2\n"
            ),
        }
    )
    return local_project


@pytest.fixture
def torch_module(torch_project: LocalProject) -> ModuleType:
    return torch_project.load("local_torch")


@pytest.fixture
def artifact_path(tmp_path: Path) -> str:
    return str(tmp_path / "torch.luml")
