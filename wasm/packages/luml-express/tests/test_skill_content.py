import re
import tarfile
from importlib.resources import files
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
import synth
from luml._skills import read_skill_file
from luml.utils.packaging import read_reference_profile

from luml_express.prompt_optimization import AnthropicProvider, OpenAIProvider


def _example(marker: str) -> str:
    root = files("luml") / "skills"
    reference = "references/luml-express.md"
    assert f"]({reference})" in read_skill_file(root, "luml-sdk")
    page = read_skill_file(root, "luml-sdk", reference)
    blocks = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    (example,) = [block for block in blocks if marker in block]
    return example


def test_tabular_example_logs_a_monitored_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    months = np.arange(60)
    train = pd.DataFrame(
        {
            "account_id": months // 2,
            "months": months,
            "churn": np.where(months < 20, "yes", "no"),
        }
    )
    namespace: dict[str, Any] = {
        "train": train,
        "new_accounts": train[["months"]].head(),
    }
    exec(_example("TabularModel.fit"), namespace)

    assert len(namespace["labels"]) == 5
    assert read_reference_profile(namespace["stored"].path) is not None


def test_forecasting_example_predicts_the_next_three_months(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    history = pd.DataFrame({"date": synth.dates(36), "sales": synth.trend(36)})
    namespace: dict[str, Any] = {"history": history}
    exec(_example("ForecastingPipeline.fit"), namespace)

    assert [row["date"] for row in namespace["forecast"]] == synth.dates(39)[-3:]
    assert tarfile.is_tarfile("sales.luml")


def test_prompt_examples_train_and_run_the_saved_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teacher-key")
    monkeypatch.setenv("OPENAI_API_KEY", "student-key")
    reply = '{"topic":"billing"}'
    with (
        patch.object(AnthropicProvider, "generate", return_value=reply),
        patch.object(
            AnthropicProvider, "batch_generate", return_value=["Pick a topic"]
        ),
        patch.object(
            OpenAIProvider, "generate", autospec=True, return_value=reply
        ) as generate,
    ):
        exec(_example("PromptOptimizationModel.fit"), {})
        artifact = Path("tickets.luml").read_bytes()
        assert b"teacher-key" not in artifact and b"student-key" not in artifact
        monkeypatch.setenv("OPENAI_API_KEY", "rotated-key")
        namespace: dict[str, Any] = {}
        exec(_example("Runtime("), namespace)

    assert namespace["answer"] == {"topic": "billing"}
    assert generate.call_args.args[0].api_key == "rotated-key"
