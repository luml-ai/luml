import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def function_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[ModuleType]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "local_features.py").write_text(
        "class Offset:\n    def __init__(self, value):\n        self.value = value\n"
    )
    script = tmp_path / "training_script.py"
    script.write_text(
        "from pathlib import Path\n"
        "from functools import lru_cache\n"
        "import numpy as np\n"
        "from local_features import Offset\n"
        "marker = Path('import-count')\n"
        "count = int(marker.read_text()) + 1 if marker.exists() else 1\n"
        "marker.write_text(str(count))\n"
        "def predict(inputs, state, factor=2):\n"
        "    return {'y': inputs['x'] * factor}\n"
        "def load(context):\n"
        "    return Offset(int(Path(context.get_filepath('offset')).read_text()))\n"
        "def with_state(inputs, state):\n"
        "    return {'y': inputs['x'] + state.value}\n"
        "def json_predict(inputs, state):\n"
        "    return {'answer': {'value': inputs['payload']['value'] + 1}}\n"
        "@lru_cache(maxsize=7, typed=True)\n"
        "def cached_load(context):\n"
        "    return int(Path(context.get_filepath('offset')).read_text())\n"
        "def with_cached_state(inputs, state):\n"
        "    return {'y': inputs['x'] + state}\n"
        "@lru_cache(maxsize=0, typed=True)\n"
        "def cached_predict(inputs, state):\n"
        "    return {'y': inputs['x'] * 2}\n"
    )
    spec = importlib.util.spec_from_file_location("training_script", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    try:
        yield module
    finally:
        sys.modules.pop("training_script", None)
        sys.modules.pop("local_features", None)
