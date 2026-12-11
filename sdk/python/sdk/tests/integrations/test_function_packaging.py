import asyncio
import gc
import importlib.util
import json
import os
import re
import sys
import tarfile
import threading
import warnings
from datetime import UTC, datetime
from functools import lru_cache, partial
from importlib.metadata import requires
from pathlib import Path
from types import ModuleType
from typing import Any

import cloudpickle
import numpy as np
import pandas as pd
import pydantic
import pytest
from fnnx.runtime import Runtime
from pydantic import BaseModel, ConfigDict, Field, Json
from sklearn.linear_model import LinearRegression

from luml.experiments.tracker import ExperimentTracker
from luml.integrations.function import save_function
from tests.conftest import LocalProject
from tests.integrations._utils import _bundled, _run

pytest_plugins = ["tests.integrations._function_fixtures"]


@pytest.fixture(autouse=True)
def _work_outside_the_sdk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # extra_code_modules="auto" would otherwise bundle the `tests` package
    monkeypatch.chdir(tmp_path)


def _archive_json(path: str, member: str) -> dict:
    with tarfile.open(path) as archive:
        file = archive.extractfile(member)
        assert file is not None
        return json.load(file)


def test_numpy_is_a_core_dependency() -> None:
    core = [r for r in requires("luml_sdk") or [] if "extra ==" not in r]
    assert any(re.match(r"numpy\b", r) for r in core)


def test_script_is_not_imported_in_fresh_environment(
    function_script: ModuleType, tmp_path: Path
) -> None:
    ref = save_function(
        function_script.predict,
        inputs={"x": np.array([1, 2])},
        path=str(tmp_path / "model.luml"),
    )
    assert Path("import-count").read_text() == "1"
    with tarfile.open(ref.path) as archive:
        assert not any("training_script" in n for n in archive.getnames())
    sys.modules.pop("training_script")
    Path("training_script.py").unlink()
    np.testing.assert_array_equal(_run(ref.path, {"x": [3, 4]})["y"], [6, 8])
    assert Path("import-count").read_text() == "1"
    assert "training_script" not in cloudpickle.list_registry_pickle_by_value()


def test_fitted_closure_runs_without_sdk(tmp_path: Path) -> None:
    model = LinearRegression().fit([[0], [1], [2]], [1, 4, 7])

    def predict(inputs: dict, state: object) -> dict:
        return {"y": model.predict(np.asarray(inputs["x"]).reshape(-1, 1))}

    ref = save_function(
        predict,
        inputs={"x": np.array([0, 1])},
        path=str(tmp_path / "fitted.luml"),
        extra_dependencies=[f"scikit-learn=={__import__('sklearn').__version__}"],
    )
    np.testing.assert_allclose(_run(ref.path, {"x": [3, 4]})["y"], [10, 13])
    deps = _archive_json(ref.path, "env.json")["python3::conda_pip"]["dependencies"]
    assert not any(d["package"].startswith("luml") for d in deps)


def test_load_reads_artifact_and_local_class(
    function_script: ModuleType, tmp_path: Path
) -> None:
    Path("offset.txt").write_text("5")
    ref = save_function(
        function_script.with_state,
        load=function_script.load,
        inputs={"x": np.array([1, 2])},
        artifacts={"offset": "offset.txt"},
        extra_code_modules=["local_features.py"],
        path=str(tmp_path / "state.luml"),
    )
    Path("offset.txt").unlink()
    Path("local_features.py").unlink()
    sys.modules.pop("local_features", None)
    np.testing.assert_array_equal(_run(ref.path, {"x": [3, 4]})["y"], [8, 9])


@pytest.mark.parametrize("dataframe", [False, True])
def test_tabular_schema_and_metadata(
    function_script: ModuleType, tmp_path: Path, dataframe: bool
) -> None:
    inputs = {"x": np.array([1, 2]), "label": np.array(["a", "b"])}
    ref = save_function(
        function_script.predict,
        inputs=pd.DataFrame(inputs) if dataframe else inputs,
        path=str(tmp_path / "schema.luml"),
        kind="tabular",
        env_vars=["TEST_SECRET"],
        manifest_model_name="example",
        manifest_model_version="2",
        manifest_model_description="description",
        manifest_extra_producer_tags=["extra"],
    )
    manifest = ref.get_manifest()
    assert [(i["name"], i["content_type"]) for i in manifest["inputs"]] == [
        ("x", "NDJSON"),
        ("label", "NDJSON"),
    ]
    assert manifest["producer_tags"] == [
        "luml.ai::function:v1",
        "luml.ai::kind_tabular:v1",
        "extra",
    ]
    assert manifest["name"] == "example"
    assert manifest["version"] == "2"
    assert manifest["description"] == "description"
    assert manifest["env_vars"] == [
        {
            "name": "TEST_SECRET",
            "description": "",
            "tags": ["dataforce.studio::runtime_secret:v1"],
        }
    ]


class _Payload(BaseModel):
    value: int


class _AliasedPayload(BaseModel):
    value: int = Field(alias="v", serialization_alias="result")


class _AliasConfiguredPayload(_AliasedPayload):
    model_config = ConfigDict(serialize_by_alias=True)


class _SerializedPayload(BaseModel):
    value: int
    parsed: Json[int]


@pytest.mark.parametrize(
    "example",
    [
        _AliasedPayload(v=2),
        _AliasConfiguredPayload(v=2),
        _SerializedPayload(value=2, parsed="3"),
    ],
)
def test_pydantic_schema_matches_serialized_example(
    function_script: ModuleType, tmp_path: Path, example: BaseModel
) -> None:
    ref = save_function(
        function_script.json_predict,
        inputs=example,
        path=str(tmp_path / "serialized.luml"),
    )
    payload = example.model_dump(mode="json", by_alias=False)
    payload["value"] = 5
    assert _run(ref.path, {"payload": payload}) == {"answer": {"value": 6}}


def test_partial_predict_runs_without_original_script(
    function_script: ModuleType, tmp_path: Path
) -> None:
    predict = partial(function_script.predict, factor=3)
    ref = save_function(
        predict,
        inputs={"x": np.array([1, 2])},
        path=str(tmp_path / "partial.luml"),
    )
    sys.modules.pop("training_script")
    Path("training_script.py").unlink()
    np.testing.assert_array_equal(_run(ref.path, {"x": [3, 4]})["y"], [9, 12])
    assert Path("import-count").read_text() == "1"
    assert "functools" not in cloudpickle.list_registry_pickle_by_value()


@pytest.mark.parametrize(
    ("cached", "cache_partial"), [("load", False), ("load", True), ("predict", False)]
)
def test_cached_function_runs_without_original_script(
    function_script: ModuleType, tmp_path: Path, cached: str, cache_partial: bool
) -> None:
    if cache_partial:
        function_script.cached_load = lru_cache(maxsize=7, typed=True)(
            partial(function_script.cached_load.__wrapped__)
        )
    Path("offset.txt").write_text("5")
    ref = save_function(
        function_script.with_cached_state
        if cached == "load"
        else function_script.cached_predict,
        load=function_script.cached_load if cached == "load" else None,
        inputs={"x": np.array([1, 2])},
        artifacts={"offset": "offset.txt"},
        path=str(tmp_path / "cached.luml"),
    )
    sys.modules.pop("training_script")
    Path("training_script.py").unlink()
    Path("offset.txt").unlink()
    with tarfile.open(ref.path) as archive:
        member = next(n for n in archive.getnames() if n.endswith("_luml_function.pkl"))
        file = archive.extractfile(member)
        assert file is not None
        predict, _, load = cloudpickle.load(file)
    function = load if cached == "load" else predict
    assert function.cache_parameters() == {
        "maxsize": 7 if cached == "load" else 0,
        "typed": True,
    }
    np.testing.assert_array_equal(
        _run(ref.path, {"x": [3, 4]})["y"], [8, 9] if cached == "load" else [6, 8]
    )
    assert Path("import-count").read_text() == "1"


@pytest.mark.parametrize("example", [{"value": 2}, _Payload(value=2)])
def test_json_schema(function_script: ModuleType, tmp_path: Path, example: Any) -> None:  # noqa: ANN401
    ref = save_function(
        function_script.json_predict,
        inputs=example,
        path=str(tmp_path / "json.luml"),
        kind="llm",
    )
    manifest = ref.get_manifest()
    assert [(i["name"], i["content_type"]) for i in manifest["inputs"]] == [
        ("payload", "JSON")
    ]
    assert "luml.ai::kind_llm:v1" in manifest["producer_tags"]
    assert _run(ref.path, {"payload": {"value": 5}}) == {"answer": {"value": 6}}


def test_tracker_logs_function(function_script: ModuleType, tmp_path: Path) -> None:
    tracker = ExperimentTracker(f"sqlite://{tmp_path / 'store'}")
    with tracker:
        experiment_id = tracker.start_experiment()
        ref = tracker.log_model(
            function_script.predict, flavor="function", inputs={"x": np.array([1, 2])}
        )
    assert Path(ref.path).is_file()
    assert len(tracker.get_models(experiment_id)) == 1
    np.testing.assert_array_equal(_run(ref.path, {"x": [5]})["y"], [10])
    with pytest.raises(ValueError, match="Cannot auto-detect"):
        tracker._detect_flavor(function_script.predict)


@pytest.mark.asyncio
async def test_async_and_load_once(tmp_path: Path) -> None:
    def load(context: object) -> dict:
        return {"count": 0}

    def predict(inputs: dict, state: dict) -> dict:
        state["count"] += 1
        return {"y": inputs["x"] + state["count"]}

    ref = save_function(
        predict,
        inputs={"x": np.array([0])},
        load=load,
        path=str(tmp_path / "async.luml"),
    )
    runtime = Runtime(ref.path)
    assert runtime.compute({"x": [0]}, dynamic_attributes={})["y"].tolist() == [1]
    result = await runtime.compute_async({"x": [0]}, dynamic_attributes={})
    assert result["y"].tolist() == [2]


@pytest.mark.parametrize("output", [1, {}, {"": [1]}])
def test_invalid_output_is_rejected(tmp_path: Path, output: Any) -> None:  # noqa: ANN401
    def predict(inputs: dict, state: object) -> Any:  # noqa: ANN401
        return output

    with pytest.raises((TypeError, ValueError), match="output"):
        save_function(predict, inputs={"value": 1}, path=str(tmp_path / "bad.luml"))
    assert not (tmp_path / "bad.luml").exists()


def test_pyfunc_subclass_keeps_source_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util

    monkeypatch.syspath_prepend(str(tmp_path))
    source = tmp_path / "custom_pyfunc.py"
    source.write_text(
        "from fnnx.variants.pyfunc import PyFunc\n"
        "from fnnx.utils import to_thread\n"
        "class CustomFunc(PyFunc):\n"
        "    def warmup(self):\n"
        "        self.offset = 2\n"
        "    def compute(self, inputs, dynamic_attributes):\n"
        "        return {'y': inputs['x'] + self.offset}\n"
        "    async def compute_async(self, inputs, dynamic_attributes):\n"
        "        return await to_thread(\n"
        "            self.fnnx_context.executor, self.compute,\n"
        "            inputs, dynamic_attributes\n"
        "        )\n"
    )
    spec = importlib.util.spec_from_file_location("custom_pyfunc", source)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        ref = save_function(
            module.CustomFunc,
            inputs={"x": np.array([1])},
            path=str(tmp_path / "custom.luml"),
        )
    finally:
        sys.modules.pop(spec.name, None)
    source.unlink()
    np.testing.assert_array_equal(_run(ref.path, {"x": [3]})["y"], [5])


def test_auto_local_modules(function_script: ModuleType, tmp_path: Path) -> None:
    Path("offset.txt").write_text("5")
    ref = save_function(
        function_script.with_state,
        load=function_script.load,
        inputs={"x": np.array([1])},
        artifacts={"offset": "offset.txt"},
        extra_code_modules="auto",
        path=str(tmp_path / "auto.luml"),
    )
    assert _bundled(ref.path) == {"local_features.py"}
    Path("local_features.py").unlink()
    sys.modules.pop("local_features", None)
    np.testing.assert_array_equal(_run(ref.path, {"x": [2]})["y"], [7])


@pytest.mark.parametrize(
    "name", ["../escape", "/absolute", "C:/absolute", "_luml_function.pkl"]
)
def test_unsafe_artifact_names_are_rejected(
    function_script: ModuleType, tmp_path: Path, name: str
) -> None:
    with pytest.raises(ValueError, match="artifact names"):
        save_function(
            function_script.predict,
            inputs={"x": np.array([1])},
            artifacts={name: "training_script.py"},
            path=str(tmp_path / "bad.luml"),
        )
    assert not (tmp_path / "bad.luml").exists()


@pytest.mark.parametrize(
    "example", [None, {"x": np.array(1)}, {"x": np.array([1]), "y": np.array([1, 2])}]
)
def test_invalid_examples_are_rejected(
    function_script: ModuleType,
    tmp_path: Path,
    example: Any,  # noqa: ANN401
) -> None:
    with pytest.raises(ValueError, match="inputs|columns"):
        save_function(
            function_script.predict, inputs=example, path=str(tmp_path / "bad.luml")
        )
    assert not (tmp_path / "bad.luml").exists()


def test_string_dataframe_columns(tmp_path: Path) -> None:
    def predict(inputs: dict, state: object) -> dict:
        return {"result": inputs["label"]}

    ref = save_function(
        predict,
        inputs=pd.DataFrame({"label": ["a", "b"]}),
        path=str(tmp_path / "strings.luml"),
    )
    np.testing.assert_array_equal(
        _run(ref.path, {"label": ["c", "d"]})["result"], ["c", "d"]
    )


async def _add_offset(inputs: dict, state: object, offset: int = 1) -> dict:
    await asyncio.sleep(0)
    return {"y": inputs["x"] + offset}


class _AsyncModel:
    def __init__(self, offset: int) -> None:
        self.offset = offset

    async def __call__(self, inputs: dict, state: object) -> dict:
        return await _add_offset(inputs, state, self.offset)


def _local_compute(path: str) -> list[int]:
    return Runtime(path).compute({"x": [1]}, dynamic_attributes={})["y"].tolist()


@pytest.mark.parametrize(
    ("predict", "offset"),
    [
        (_add_offset, 1),
        (_AsyncModel(2), 2),
        (partial(_add_offset, offset=3), 3),
        (_AsyncModel(4).__call__, 4),
    ],
)
@pytest.mark.asyncio
async def test_async_predict_compute_and_compute_async(
    tmp_path: Path,
    predict: Any,  # noqa: ANN401
    offset: int,
) -> None:
    ref = save_function(
        predict, inputs={"x": np.array([0])}, path=str(tmp_path / "async.luml")
    )
    runtime = Runtime(ref.path)
    assert runtime.compute({"x": [1]}, dynamic_attributes={})["y"].tolist() == [
        1 + offset
    ]
    result = await runtime.compute_async({"x": [1]}, dynamic_attributes={})
    assert result["y"].tolist() == [1 + offset]


def test_async_predict_runs_in_fresh_environment(tmp_path: Path) -> None:
    async def predict(inputs: dict, state: object) -> dict:
        await asyncio.sleep(0)
        return {"y": np.asarray(inputs["x"]) * 2}

    ref = save_function(
        predict, inputs={"x": np.array([1])}, path=str(tmp_path / "async.luml")
    )
    np.testing.assert_array_equal(_run(ref.path, {"x": [3, 4]})["y"], [6, 8])


@pytest.mark.asyncio
async def test_mapping_predict_uses_matching_call_style(tmp_path: Path) -> None:
    def predict(inputs: dict, state: object) -> dict:
        return {"y": inputs["x"] + 1}

    ref = save_function(
        {"sync": predict, "async": partial(_add_offset, offset=2)},
        inputs={"x": np.array([0])},
        path=str(tmp_path / "both.luml"),
    )
    runtime = Runtime(ref.path)
    assert runtime.compute({"x": [1]}, dynamic_attributes={})["y"].tolist() == [2]
    result = await runtime.compute_async({"x": [1]}, dynamic_attributes={})
    assert result["y"].tolist() == [3]


@pytest.mark.parametrize("key", ["sync", "async"])
def test_single_key_mapping_predict(tmp_path: Path, key: str) -> None:
    def predict(inputs: dict, state: object) -> dict:
        return {"y": inputs["x"] + 1}

    ref = save_function(
        {key: predict if key == "sync" else _add_offset},
        inputs={"x": np.array([0])},
        path=str(tmp_path / "single.luml"),
    )
    assert _local_compute(ref.path) == [2]


def _sync_predict(inputs: dict, state: object) -> dict:
    return {"y": inputs["x"]}


async def _renamed_output(inputs: dict, state: object) -> dict:
    return {"z": inputs["x"]}


@pytest.mark.parametrize(
    ("predict", "error", "match"),
    [
        ({"sync": _sync_predict, "async": _renamed_output}, ValueError, "output names"),
        ({}, ValueError, "nonempty subset"),
        ({"sync": _sync_predict, "other": _add_offset}, ValueError, "nonempty subset"),
        ({"async": _sync_predict}, TypeError, "async callable"),
        ({"sync": _add_offset}, TypeError, "sync callable"),
        ({"sync": 1}, TypeError, "sync callable"),
        (1, TypeError, "callable"),
    ],
)
def test_invalid_predict_forms_are_rejected(
    tmp_path: Path,
    predict: Any,  # noqa: ANN401
    error: type[Exception],
    match: str,
) -> None:
    with pytest.raises(error, match=match):
        save_function(
            predict, inputs={"x": np.array([1])}, path=str(tmp_path / "bad.luml")
        )
    assert not (tmp_path / "bad.luml").exists()


def test_env_vars_string_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="env_vars must be a list of names"):
        save_function(
            _sync_predict,
            inputs={"x": np.array([1])},
            env_vars="TOKEN",
            path=str(tmp_path / "bad.luml"),
        )
    assert not (tmp_path / "bad.luml").exists()


def test_async_load_is_rejected_before_running(tmp_path: Path) -> None:
    calls: list[str] = []

    async def load(context: object) -> None:
        calls.append("load")

    def predict(inputs: dict, state: object) -> dict:
        calls.append("predict")
        return {"y": inputs["x"]}

    with pytest.raises(TypeError, match="load must be a sync function"):
        save_function(
            predict,
            load=load,
            inputs={"x": np.array([1])},
            path=str(tmp_path / "bad.luml"),
        )
    assert calls == []


def test_sync_predict_returning_coroutine_is_rejected(tmp_path: Path) -> None:
    def predict(inputs: dict, state: object) -> Any:  # noqa: ANN401
        return _add_offset(inputs, state)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(TypeError, match="async function"):
            save_function(
                predict, inputs={"x": np.array([1])}, path=str(tmp_path / "bad.luml")
            )
        gc.collect()
    assert not [w for w in caught if issubclass(w.category, RuntimeWarning)]


@pytest.mark.asyncio
async def test_async_predict_saved_and_computed_inside_running_loop(
    tmp_path: Path,
) -> None:
    ref = save_function(
        _add_offset, inputs={"x": np.array([0])}, path=str(tmp_path / "loop.luml")
    )
    assert _local_compute(ref.path) == [2]


@pytest.mark.asyncio
async def test_async_calls_run_concurrently_on_caller_loop(tmp_path: Path) -> None:
    counter = {"in_flight": 0, "max": 0}

    async def predict(inputs: dict, state: object) -> dict:
        counter["in_flight"] += 1
        counter["max"] = max(counter["max"], counter["in_flight"])
        for _ in range(3):
            await asyncio.sleep(0)
        counter["in_flight"] -= 1
        return {"max": np.array([counter["max"]])}

    ref = save_function(
        predict, inputs={"x": np.array([0])}, path=str(tmp_path / "gather.luml")
    )
    runtime = Runtime(ref.path)
    results = await asyncio.gather(
        *(runtime.compute_async({"x": [0]}, dynamic_attributes={}) for _ in range(4))
    )
    assert max(int(r["max"][0]) for r in results) > 1


def test_loop_bound_state_survives_sync_calls(tmp_path: Path) -> None:
    bound: dict[str, Any] = {}

    async def predict(inputs: dict, state: object) -> dict:
        loop = asyncio.get_running_loop()
        if "loop" not in bound:
            bound["loop"], bound["lock"] = loop, asyncio.Lock()
        assert bound["loop"] is loop
        async with bound["lock"]:
            return {"y": inputs["x"]}

    ref = save_function(
        predict, inputs={"x": np.array([0])}, path=str(tmp_path / "bound.luml")
    )
    runtime = Runtime(ref.path)
    for _ in range(3):
        assert runtime.compute({"x": [1]}, dynamic_attributes={})["y"].tolist() == [1]


def test_background_loop_stops_with_model(tmp_path: Path) -> None:
    ref = save_function(
        _add_offset, inputs={"x": np.array([0])}, path=str(tmp_path / "stop.luml")
    )
    before = set(threading.enumerate())
    runtime = Runtime(ref.path)
    runtime.compute({"x": [1]}, dynamic_attributes={})
    (thread,) = set(threading.enumerate()) - before
    assert thread.name == "luml-function-loop"
    del runtime
    gc.collect()
    thread.join(timeout=10)
    assert not thread.is_alive()


def test_tracker_logs_async_function(tmp_path: Path) -> None:
    tracker = ExperimentTracker(f"sqlite://{tmp_path / 'store'}")
    with tracker:
        tracker.start_experiment()
        ref = tracker.log_model(
            {"sync": _sync_predict, "async": _add_offset},
            flavor="function",
            inputs={"x": np.array([1])},
        )
    assert _local_compute(ref.path) == [1]


class _Answer(BaseModel):
    value: int = Field(alias="v")
    at: datetime


_ANSWER_SCHEMA = _Answer.model_json_schema(mode="serialization", by_alias=False)


def _answer_predict(inputs: dict, state: object) -> dict:
    return {
        "answer": _Answer(
            v=inputs["payload"]["value"] + 1, at=datetime(2026, 1, 2, tzinfo=UTC)
        )
    }


_ANSWER_JSON = {"value": 3, "at": "2026-01-02T00:00:00Z"}


def test_outputs_skip_load_and_predict_at_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def load(context: object) -> int:
        calls.append("load")
        return int(os.environ["LUML_TEST_OFFSET"])

    def predict(inputs: dict, state: int) -> dict:
        calls.append("predict")
        return {"y": inputs["x"] + state}

    monkeypatch.delenv("LUML_TEST_OFFSET", raising=False)
    ref = save_function(
        predict,
        inputs={"x": np.array([1])},
        load=load,
        outputs={"y": np.array([1])},
        path=str(tmp_path / "declared.luml"),
    )
    assert calls == []
    monkeypatch.setenv("LUML_TEST_OFFSET", "5")
    assert _local_compute(ref.path) == [6]


@pytest.mark.parametrize("declared", [True, False])
def test_pydantic_output_is_returned_as_json(tmp_path: Path, declared: bool) -> None:
    ref = save_function(
        _answer_predict,
        inputs={"value": 1},
        outputs={"answer": _Answer} if declared else None,
        path=str(tmp_path / "answer.luml"),
    )
    assert _archive_json(ref.path, "dtypes.json")["ext::output_answer"] == (
        _ANSWER_SCHEMA
    )
    result = Runtime(ref.path).compute({"payload": {"value": 2}}, dynamic_attributes={})
    expected = _Answer(v=3, at=datetime(2026, 1, 2, tzinfo=UTC))
    assert result == {"answer": expected.model_dump(mode="json", by_alias=False)}
    assert result == {"answer": _ANSWER_JSON}


def test_outputs_array_example_and_class(tmp_path: Path) -> None:
    def predict(inputs: dict, state: object) -> dict:
        raise AssertionError("predict must not run at save")

    ref = save_function(
        predict,
        inputs={"value": 1},
        outputs={"scores": np.zeros((1, 3)), "answer": _Answer},
        path=str(tmp_path / "mixed.luml"),
    )
    scores, answer = ref.get_manifest()["outputs"]
    assert (scores["name"], scores["content_type"], scores["shape"]) == (
        "scores",
        "NDJSON",
        ["batch", 3],
    )
    assert (answer["name"], answer["content_type"]) == ("answer", "JSON")
    assert _archive_json(ref.path, "dtypes.json")[answer["dtype"]] == _ANSWER_SCHEMA


def test_inputs_class_with_outputs(tmp_path: Path) -> None:
    ref = save_function(
        _answer_predict,
        inputs=_Payload,
        outputs={"answer": _Answer},
        path=str(tmp_path / "class.luml"),
    )
    assert _archive_json(ref.path, "dtypes.json")["ext::payload"] == (
        _Payload.model_json_schema(mode="serialization", by_alias=False)
    )
    runtime = Runtime(ref.path)
    result = runtime.compute({"payload": {"value": 2}}, dynamic_attributes={})
    assert result == {"answer": _ANSWER_JSON}
    with pytest.raises(ValueError, match="integer"):
        runtime.compute({"payload": {"value": "x"}}, dynamic_attributes={})


def test_inputs_class_without_outputs_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="unless outputs is given"):
        save_function(_answer_predict, inputs=_Payload, path=str(tmp_path / "bad.luml"))
    assert not (tmp_path / "bad.luml").exists()


@pytest.mark.parametrize("outputs", [{}, [("y", 1)], 1])
def test_invalid_declared_outputs_are_rejected(
    tmp_path: Path,
    outputs: Any,  # noqa: ANN401
) -> None:
    with pytest.raises(TypeError, match="outputs must be a nonempty mapping"):
        save_function(
            _sync_predict,
            inputs={"x": np.array([1])},
            outputs=outputs,
            path=str(tmp_path / "bad.luml"),
        )
    assert not (tmp_path / "bad.luml").exists()


def test_pyfunc_subclass_with_outputs_is_not_instantiated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delenv("LUML_TEST_OFFSET", raising=False)
    source = tmp_path / "declared_pyfunc.py"
    source.write_text(
        "import os\n"
        "from fnnx.variants.pyfunc import PyFunc\n"
        "from fnnx.utils import to_thread\n"
        "created = []\n"
        "class DeclaredFunc(PyFunc):\n"
        "    def __init__(self, *args, **kwargs):\n"
        "        created.append(self)\n"
        "        super().__init__(*args, **kwargs)\n"
        "    def warmup(self):\n"
        "        self.offset = int(os.environ['LUML_TEST_OFFSET'])\n"
        "    def compute(self, inputs, dynamic_attributes):\n"
        "        return {'y': inputs['x'] + self.offset}\n"
        "    async def compute_async(self, inputs, dynamic_attributes):\n"
        "        return await to_thread(\n"
        "            self.fnnx_context.executor, self.compute,\n"
        "            inputs, dynamic_attributes\n"
        "        )\n"
    )
    spec = importlib.util.spec_from_file_location("declared_pyfunc", source)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        ref = save_function(
            module.DeclaredFunc,
            inputs={"x": np.array([1])},
            outputs={"y": np.array([1])},
            path=str(tmp_path / "declared.luml"),
        )
        assert module.created == []
    finally:
        sys.modules.pop(spec.name, None)
    monkeypatch.setenv("LUML_TEST_OFFSET", "2")
    assert _local_compute(ref.path) == [3]


@pytest.mark.asyncio
async def test_async_predict_with_outputs_is_not_awaited_at_save(
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    async def predict(inputs: dict, state: object) -> dict:
        calls.append("predict")
        await asyncio.sleep(0)
        return {"y": inputs["x"] + 1}

    ref = save_function(
        predict,
        inputs={"x": np.array([0])},
        outputs={"y": np.array([0])},
        path=str(tmp_path / "async.luml"),
    )
    assert calls == []
    runtime = Runtime(ref.path)
    assert runtime.compute({"x": [1]}, dynamic_attributes={})["y"].tolist() == [2]
    result = await runtime.compute_async({"x": [1]}, dynamic_attributes={})
    assert result["y"].tolist() == [2]


def test_tracker_forwards_outputs(tmp_path: Path) -> None:
    tracker = ExperimentTracker(f"sqlite://{tmp_path / 'store'}")
    with tracker:
        tracker.start_experiment()
        ref = tracker.log_model(
            _answer_predict,
            flavor="function",
            inputs=_Payload,
            outputs={"answer": _Answer},
        )
    assert _archive_json(ref.path, "dtypes.json")["ext::output_answer"] == (
        _ANSWER_SCHEMA
    )


def test_pydantic_output_runs_in_fresh_environment(tmp_path: Path) -> None:
    ref = save_function(
        _answer_predict,
        inputs=_Payload,
        outputs={"answer": _Answer},
        path=str(tmp_path / "fresh.luml"),
        extra_dependencies=[f"pydantic=={pydantic.VERSION}"],
    )
    assert _run(ref.path, {"payload": {"value": 2}}) == {"answer": _ANSWER_JSON}


_TRAIN_SCRIPT = (
    "from {module} import double\n"
    "def predict(inputs, state):\n"
    "    return {{'y': double(inputs['x'])}}\n"
)
_DOUBLE = "def double(x):\n    return x * 2\n"


def _save_script_predict(
    local_project: LocalProject, sources: dict[str, str], module: str
) -> str:
    local_project.write({"train.py": _TRAIN_SCRIPT.format(module=module), **sources})
    script = local_project.run_as_main("train.py")
    path = local_project.root.parent / "model.luml"
    save_function(script.predict, inputs={"x": np.array([1, 2])}, path=str(path))
    local_project.remove()
    return str(path)


def test_default_bundles_flat_package_not_the_script(
    local_project: LocalProject,
) -> None:
    path = _save_script_predict(
        local_project,
        {"mypkg/__init__.py": "", "mypkg/utils.py": _DOUBLE},
        "mypkg.utils",
    )
    assert _bundled(path) == {"mypkg", "mypkg/__init__.py", "mypkg/utils.py"}
    np.testing.assert_array_equal(_run(path, {"x": [3, 4]})["y"], [6, 8])


@pytest.mark.parametrize(
    ("sources", "module", "path_entry"),
    [
        (
            {"src/mypkg/__init__.py": "", "src/mypkg/utils.py": _DOUBLE},
            "mypkg.utils",
            "src",
        ),
        ({"nspkg/utils.py": _DOUBLE}, "nspkg.utils", "."),
    ],
    ids=["src-layout", "namespace"],
)
def test_default_bundles_src_layout_and_namespace_packages(
    local_project: LocalProject,
    sources: dict[str, str],
    module: str,
    path_entry: str,
) -> None:
    local_project.monkeypatch.syspath_prepend(str(local_project.root / path_entry))
    path = _save_script_predict(local_project, sources, module)
    package = module.split(".")[0]
    assert _bundled(path) >= {package, f"{package}/utils.py"}
    assert "train.py" not in _bundled(path)
    assert _local_compute(path) == [2]


def test_default_bundles_state_class_from_sibling_module(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write(
        {
            "mypkg/__init__.py": "",
            "mypkg/state.py": "class Offset:\n    value = 4\n",
            "mypkg/model.py": (
                "from mypkg.state import Offset\n"
                "def load(context):\n"
                "    return Offset()\n"
                "def predict(inputs, state):\n"
                "    return {'y': inputs['x'] + state.value}\n"
            ),
        }
    )
    model = local_project.load("mypkg.model")
    ref = save_function(
        model.predict,
        load=model.load,
        inputs={"x": np.array([1])},
        path=str(tmp_path / "state.luml"),
    )
    local_project.remove()
    assert _bundled(ref.path) == {
        "mypkg",
        "mypkg/__init__.py",
        "mypkg/model.py",
        "mypkg/state.py",
    }
    assert _local_compute(ref.path) == [5]


def test_default_bundles_package_data_with_a_warning(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write(
        {
            "mypkg/__init__.py": "",
            "mypkg/table.json": '{"offset": 7}',
            "mypkg/lookup.py": (
                "import json\n"
                "from pathlib import Path\n"
                "def offset():\n"
                "    table = Path(__file__).parent / 'table.json'\n"
                "    return json.loads(table.read_text())['offset']\n"
            ),
            "train_lookup.py": (
                "from mypkg.lookup import offset\n"
                "def predict(inputs, state):\n"
                "    return {'y': inputs['x'] + offset()}\n"
            ),
        }
    )
    train = local_project.load("train_lookup")
    with pytest.warns(UserWarning, match=r"mypkg \(1 files: table.json\)"):
        ref = save_function(
            train.predict, inputs={"x": np.array([1])}, path=str(tmp_path / "d.luml")
        )
    local_project.remove()
    assert "mypkg/table.json" in _bundled(ref.path)
    np.testing.assert_array_equal(_run(ref.path, {"x": [1, 2]})["y"], [8, 9])


def test_default_leaves_out_the_functions_own_module(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write(
        {
            "features.py": _DOUBLE,
            "train_mod.py": _TRAIN_SCRIPT.format(module="features"),
        }
    )
    train = local_project.load("train_mod")
    ref = save_function(
        train.predict, inputs={"x": np.array([1])}, path=str(tmp_path / "m.luml")
    )
    local_project.remove()
    assert _bundled(ref.path) == {"features.py"}
    assert _local_compute(ref.path) == [2]


@pytest.mark.parametrize("disabled", [None, []])
def test_disabled_local_modules_bundle_nothing(
    local_project: LocalProject, tmp_path: Path, disabled: list[str] | None
) -> None:
    local_project.write({"features.py": _DOUBLE})
    features = local_project.load("features")

    def predict(inputs: dict, state: object) -> dict:
        return {"y": features.double(inputs["x"])}

    ref = save_function(
        predict,
        inputs={"x": np.array([1])},
        extra_code_modules=disabled,
        path=str(tmp_path / "none.luml"),
    )
    assert _bundled(ref.path) == set()


def test_explicit_src_package(local_project: LocalProject, tmp_path: Path) -> None:
    local_project.write(
        {"src/mypkg/__init__.py": "", "src/mypkg/utils.py": _DOUBLE, "data.csv": ""}
    )
    utils = local_project.load("mypkg.utils", path_entry="src")
    double = utils.double

    def predict(inputs: dict, state: object) -> dict:
        return {"y": double(inputs["x"])}

    ref = save_function(
        predict,
        inputs={"x": np.array([1])},
        extra_code_modules=["src/mypkg"],
        path=str(tmp_path / "explicit.luml"),
    )
    local_project.remove()
    assert _bundled(ref.path) == {"mypkg", "mypkg/__init__.py", "mypkg/utils.py"}
    assert _local_compute(ref.path) == [2]


@pytest.mark.parametrize(
    ("modules", "error"),
    [
        (["missing.py"], FileNotFoundError),
        (["a/mypkg", "b/mypkg"], ValueError),
        (["/nowhere/at/all"], FileNotFoundError),
    ],
)
def test_bad_extra_code_modules_leave_no_artifact(
    local_project: LocalProject,
    tmp_path: Path,
    modules: list[str],
    error: type[Exception],
) -> None:
    local_project.write({"a/mypkg/__init__.py": "", "b/mypkg/__init__.py": ""})
    with pytest.raises(error):
        save_function(
            _sync_predict,
            inputs={"x": np.array([1])},
            extra_code_modules=modules,
            path=str(tmp_path / "bad.luml"),
        )
    assert not (tmp_path / "bad.luml").exists()


def test_pyfunc_subclass_bundles_sibling_module(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write(
        {
            "offsets.py": "OFFSET = 3\n",
            "custom_model.py": (
                "from fnnx.variants.pyfunc import PyFunc\n"
                "from fnnx.utils import to_thread\n"
                "from offsets import OFFSET\n"
                "class SiblingFunc(PyFunc):\n"
                "    def warmup(self):\n"
                "        pass\n"
                "    def compute(self, inputs, dynamic_attributes):\n"
                "        return {'y': inputs['x'] + OFFSET}\n"
                "    async def compute_async(self, inputs, dynamic_attributes):\n"
                "        return await to_thread(\n"
                "            self.fnnx_context.executor, self.compute,\n"
                "            inputs, dynamic_attributes\n"
                "        )\n"
            ),
        }
    )
    module = local_project.load("custom_model")
    ref = save_function(
        module.SiblingFunc,
        inputs={"x": np.array([1])},
        path=str(tmp_path / "sibling.luml"),
    )
    local_project.remove()
    assert _bundled(ref.path) == {"offsets.py"}
    assert _local_compute(ref.path) == [4]


def test_explicit_file_in_namespace_package(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write({"utils/helpers.py": _DOUBLE})
    helpers = local_project.load("utils.helpers")
    double = helpers.double

    def predict(inputs: dict, state: object) -> dict:
        return {"y": double(inputs["x"])}

    ref = save_function(
        predict,
        inputs={"x": np.array([1])},
        extra_code_modules=["utils/helpers.py"],
        path=str(tmp_path / "namespace.luml"),
    )
    local_project.remove()
    assert _bundled(ref.path) == {"utils", "utils/helpers.py"}
    assert _local_compute(ref.path) == [2]


@pytest.mark.parametrize("extra_code_modules", ["auto", None])
def test_main_without_a_file(
    local_project: LocalProject,
    tmp_path: Path,
    extra_code_modules: str | None,
) -> None:
    main = ModuleType("__main__")
    local_project.monkeypatch.setitem(sys.modules, "__main__", main)
    exec(
        "def predict(inputs, state):\n    return {'y': inputs['x'] * 2}\n",
        vars(main),
    )
    ref = save_function(
        main.predict,
        inputs={"x": np.array([1])},
        extra_code_modules=extra_code_modules,  # ty: ignore[invalid-argument-type]
        path=str(tmp_path / "notebook.luml"),
    )
    assert _bundled(ref.path) == set()
    assert _local_compute(ref.path) == [2]
