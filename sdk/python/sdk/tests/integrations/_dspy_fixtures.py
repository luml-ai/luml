import importlib
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def dspy_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[ModuleType]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "dummy_model.py").write_text(
        "from dspy.utils.dummies import DummyLM\n"
        "class SavedDummyLM(DummyLM):\n"
        "    def __init__(self):\n"
        '        super().__init__({"question": {"answer": 4}}, follow_examples=True)\n'
        "    def _use_example(self, messages):\n"
        "        return super()._use_example(messages) or self._format_answer_fields(\n"
        '            {"answer": 4})\n'
        "    def dump_state(self):\n"
        '        return {"_dspy_lm_class": "dummy_model.SavedDummyLM",\n'
        '                "model": self.model}\n'
        "    @classmethod\n"
        "    def load_state(cls, state):\n"
        "        return cls()\n"
        "class ScriptedLM(DummyLM):\n"
        "    def __init__(self, answers):\n"
        "        super().__init__(answers)\n"
        "        self.answers_state = answers\n"
        "    def dump_state(self):\n"
        '        return {"_dspy_lm_class": "dummy_model.ScriptedLM",\n'
        '                "model": self.model, "answers": self.answers_state}\n'
        "    @classmethod\n"
        "    def load_state(cls, state):\n"
        '        return cls(state["answers"])\n'
    )
    (tmp_path / "dspy_program.py").write_text(
        "import dspy\n"
        "class Answer(dspy.Signature):\n"
        "    question: str = dspy.InputField()\n"
        "    answer: int = dspy.OutputField()\n"
        "program = dspy.Predict(Answer)\n"
        "def factory():\n"
        "    return dspy.Predict(Answer)\n"
    )
    module = importlib.import_module("dspy_program")
    try:
        yield module
    finally:
        sys.modules.pop("dspy_program", None)
        sys.modules.pop("dummy_model", None)
