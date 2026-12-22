import json
import tarfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("onnx")
pytest.importorskip("onnxruntime")
import fnnx  # noqa: E402
import onnx  # noqa: E402
import onnxruntime as ort  # noqa: E402
from fnnx.runtime import Runtime  # noqa: E402
from onnx import ModelProto, TensorProto, helper  # noqa: E402

from luml.artifacts.model import ModelReference  # noqa: E402
from luml.experiments.tracker import ExperimentTracker  # noqa: E402
from luml.integrations.onnx import save_onnx  # noqa: E402
from tests.integrations._utils import _run  # noqa: E402

pytest_plugins = ["tests.integrations._onnx_fixtures"]


def _json(path: str, member: str) -> dict:
    with tarfile.open(path) as archive:
        file = archive.extractfile(member)
        assert file is not None
        return json.load(file)


@pytest.mark.parametrize("source", ["proto", "path", "string"])
def test_pipeline_runs_in_fresh_environment(
    onnx_model: ModelProto, onnx_path: Path, tmp_path: Path, source: str
) -> None:
    original = onnx_model.SerializeToString()
    model = {"proto": onnx_model, "path": onnx_path, "string": str(onnx_path)}[source]
    ref = save_onnx(model, path=str(tmp_path / "model.luml"))
    assert isinstance(ref, ModelReference)
    session = ort.InferenceSession(original, providers=["CPUExecutionProvider"])
    onnx_path.unlink()
    for batch in (1, 3):
        features = np.arange(batch * 2, dtype=np.float32).reshape(batch, 2)
        expected = session.run(None, {"features": features})[0]
        actual = _run(ref.path, {"features": features.tolist()})
        np.testing.assert_array_equal(actual["prediction"], expected)
    assert onnx_model.SerializeToString() == original
    manifest = ref.get_manifest()
    assert manifest["variant"] == "pipeline"
    for role, name in (("inputs", "features"), ("outputs", "prediction")):
        assert manifest[role] == [
            {
                "name": name,
                "content_type": "NDJSON",
                "tags": None,
                "dtype": "Array[float32]",
                "shape": ["examples", 2],
            }
        ]
    assert _json(ref.path, "ops.json")[0]["op"] == "ONNX_v1"
    with tarfile.open(ref.path) as archive:
        assert not any(name.endswith(".py") for name in archive.getnames())


def test_accelerator_dependencies_and_metadata(
    onnx_model: ModelProto, tmp_path: Path
) -> None:
    # the fixture group pins the runtime to the documented CUDA 13 build
    ref = save_onnx(
        onnx_model,
        path=str(tmp_path / "cuda.luml"),
        cuda_runtime="13.0",
        extra_dependencies=["cloudpickle==3.1.2"],
        manifest_model_name="example",
        manifest_model_version="2",
        manifest_model_description="description",
        manifest_extra_producer_tags=["extra"],
    )
    dependencies = _json(ref.path, "env.json")["python3::conda_pip"]["dependencies"]
    by_package = {dep["package"]: dep for dep in dependencies}
    for package, accelerator in (
        ("onnxruntime", "cpu"),
        ("onnxruntime-gpu[cuda,cudnn]", "cuda"),
    ):
        assert by_package[f"{package}=={ort.__version__}"]["condition"][
            "accelerator"
        ] == [accelerator]
    assert f"numpy=={np.__version__}" in by_package
    assert f"fnnx=={fnnx.__version__}" in by_package
    assert "cloudpickle==3.1.2" in by_package
    manifest = ref.get_manifest()
    assert manifest["producer_tags"] == [
        "luml.ai::onnx:v1",
        "luml.ai::kind_tabular:v1",
        "luml.ai::accelerator_cpu:v1",
        "luml.ai::accelerator_cuda13:v1",
        "luml.ai::cuda_runtime_13_0:v1",
        "extra",
    ]
    assert (manifest["name"], manifest["version"], manifest["description"]) == (
        "example",
        "2",
        "description",
    )


def test_default_declares_both_accelerators_without_cuda_tags(
    onnx_model: ModelProto, tmp_path: Path
) -> None:
    ref = save_onnx(onnx_model, path=str(tmp_path / "cpu.luml"))
    deps = _json(ref.path, "env.json")["python3::conda_pip"]["dependencies"]
    runtime_deps = {
        dep["package"]: dep["condition"]["accelerator"]
        for dep in deps
        if dep["package"].startswith("onnxruntime")
    }
    assert runtime_deps == {
        f"onnxruntime=={ort.__version__}": ["cpu"],
        f"onnxruntime-gpu[cuda,cudnn]=={ort.__version__}": ["cuda"],
    }
    assert ref.get_manifest()["producer_tags"] == [
        "luml.ai::onnx:v1",
        "luml.ai::kind_tabular:v1",
        "luml.ai::accelerator_cpu:v1",
    ]


def test_external_weights_are_bundled(onnx_model: ModelProto, tmp_path: Path) -> None:
    path = tmp_path / "external.onnx"
    onnx.save_model(
        onnx_model,
        path,
        save_as_external_data=True,
        all_tensors_to_one_file=True,
        location="weights.bin",
        size_threshold=0,
    )
    ref = save_onnx(path, path=str(tmp_path / "external.luml"))
    path.unlink()
    (tmp_path / "weights.bin").unlink()
    np.testing.assert_array_equal(
        _run(ref.path, {"features": [[1, 2]]})["prediction"], [[3.0, 5.0]]
    )


@pytest.mark.parametrize("explicit", [True, False])
def test_tracker_flavor(
    onnx_model: ModelProto, onnx_path: Path, tmp_path: Path, explicit: bool
) -> None:
    with ExperimentTracker(f"sqlite://{tmp_path / 'store'}") as tracker:
        tracker.start_experiment()
        ref = tracker.log_model(
            onnx_path if explicit else onnx_model,
            **({"flavor": "onnx"} if explicit else {}),
        )
    assert "luml.ai::onnx:v1" in ref.get_manifest()["producer_tags"]


def test_tracker_rejects_runtime_session_and_code_modules(
    onnx_model: ModelProto, onnx_path: Path, tmp_path: Path
) -> None:
    session = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
    with ExperimentTracker(f"sqlite://{tmp_path / 'store'}") as tracker:
        tracker.start_experiment()
        with pytest.raises(ValueError, match="Cannot auto-detect flavor"):
            tracker.log_model(session)
        with pytest.raises(ValueError, match="do not support Python modules"):
            tracker.log_model(onnx_model, extra_code_modules="auto")
        ref = tracker.log_model(onnx_model, extra_code_modules=[])
    assert "luml.ai::onnx:v1" in ref.get_manifest()["producer_tags"]


@pytest.mark.parametrize("runtime", ["12.8", "13.1", "11.8", "bad", "13", "13.0.0"])
def test_invalid_cuda_runtime_preserves_output(
    onnx_model: ModelProto, tmp_path: Path, runtime: str
) -> None:
    target = tmp_path / "existing.luml"
    target.write_bytes(b"existing artifact")
    with pytest.raises(ValueError, match="CUDA runtime"):
        save_onnx(onnx_model, path=str(target), cuda_runtime=runtime)
    assert target.read_bytes() == b"existing artifact"


@pytest.mark.parametrize("dtype", [TensorProto.FLOAT16, TensorProto.UINT8])
def test_unsupported_dtype(onnx_model: ModelProto, tmp_path: Path, dtype: int) -> None:
    onnx_model.graph.input[0].type.tensor_type.elem_type = dtype
    with pytest.raises(ValueError, match="unsupported.*type"):
        save_onnx(onnx_model, path=str(tmp_path / "bad.luml"))


def test_missing_rank(onnx_model: ModelProto, tmp_path: Path) -> None:
    onnx_model.graph.input[0].type.tensor_type.ClearField("shape")
    with pytest.raises(ValueError, match="rank"):
        save_onnx(onnx_model, path=str(tmp_path / "bad.luml"))


def test_invalid_model_and_path(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="ModelProto"):
        save_onnx(1, path=str(tmp_path / "bad.luml"))
    with pytest.raises(FileNotFoundError):
        save_onnx(tmp_path / "missing.onnx", path=str(tmp_path / "bad.luml"))


def test_cannot_overwrite_source(onnx_path: Path) -> None:
    original = onnx_path.read_bytes()
    with pytest.raises(ValueError, match="overwrite"):
        save_onnx(onnx_path, path=str(onnx_path))
    assert onnx_path.read_bytes() == original


@pytest.mark.parametrize(
    ("element", "dtype"),
    [
        (TensorProto.DOUBLE, "float64"),
        (TensorProto.INT32, "int32"),
        (TensorProto.INT64, "int64"),
        (TensorProto.BOOL, "bool"),
        (TensorProto.STRING, "string"),
    ],
)
def test_tensor_schema_types(tmp_path: Path, element: int, dtype: str) -> None:
    model = helper.make_model(
        helper.make_graph(
            [helper.make_node("Identity", ["x"], ["y"])],
            "identity",
            [helper.make_tensor_value_info("x", element, ["batch", 2])],
            [helper.make_tensor_value_info("y", element, ["batch", 2])],
        ),
        opset_imports=[helper.make_opsetid("", 18)],
        ir_version=10,
    )
    ref = save_onnx(model, path=str(tmp_path / "typed.luml"))
    assert ref.get_manifest()["inputs"][0]["dtype"] == f"Array[{dtype}]"
    assert ref.get_manifest()["outputs"][0]["dtype"] == f"Array[{dtype}]"
    values = [["a", "b"]] if element == TensorProto.STRING else [[1, 0]]
    np.testing.assert_array_equal(
        Runtime(ref.path).compute({"x": values}, dynamic_attributes={})["y"], values
    )


@pytest.mark.parametrize("mode", ["all", "explicit"])
@pytest.mark.parametrize("cuda_runtime", [None, "13.0"])
def test_dependency_overrides(
    onnx_model: ModelProto,
    tmp_path: Path,
    mode: str,
    cuda_runtime: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "luml.integrations.onnx.packaging.find_dependencies",
        lambda: (["numpy==2.5.4", "onnxruntime==1.30.0", "fnnx==0.2.0"], []),
    )
    ref = save_onnx(
        onnx_model,
        path=str(tmp_path / "dependencies.luml"),
        dependencies="all" if mode == "all" else ["numpy==2.5.4+local"],
        extra_dependencies=["cloudpickle==3.1.2", "ONNXRuntime.GPU==0.0"],
        cuda_runtime=cuda_runtime,
    )
    deps = _json(ref.path, "env.json")["python3::conda_pip"]["dependencies"]
    assert sum(dep["package"].startswith("onnxruntime==") for dep in deps) == 1
    assert {
        dep["package"]: dep["condition"]["accelerator"]
        for dep in deps
        if "onnxruntime-gpu" in dep["package"]
    } == {f"onnxruntime-gpu[cuda,cudnn]=={ort.__version__}": ["cuda"]}
    assert all(not dep["package"].endswith("==0.0") for dep in deps)
    assert any(dep["package"] == "numpy==2.5.4" for dep in deps)
    assert any(dep["package"] == "cloudpickle==3.1.2" for dep in deps)


@pytest.mark.parametrize(
    ("version", "runtime"), [("1.21.0", "12.8"), ("1.26.1+local", "12.8")]
)
def test_cuda12_builds(
    onnx_model: ModelProto,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
    runtime: str,
) -> None:
    monkeypatch.setattr(ort, "__version__", version)
    ref = save_onnx(
        onnx_model, path=str(tmp_path / "cuda12.luml"), cuda_runtime=runtime
    )
    assert "luml.ai::cuda_runtime_12_8:v1" in ref.get_manifest()["producer_tags"]
    deps = _json(ref.path, "env.json")["python3::conda_pip"]["dependencies"]
    assert any(
        dep["package"] == f"onnxruntime-gpu[cuda,cudnn]=={version.split('+')[0]}"
        for dep in deps
    )


def test_initializer_inputs_are_not_runtime_inputs(
    onnx_model: ModelProto, tmp_path: Path
) -> None:
    onnx_model.graph.input.append(
        helper.make_tensor_value_info("offset", TensorProto.FLOAT, [2])
    )
    ref = save_onnx(onnx_model, path=str(tmp_path / "initializers.luml"))
    assert [value["name"] for value in ref.get_manifest()["inputs"]] == ["features"]


def test_invalid_external_data_preserves_output(
    onnx_model: ModelProto, tmp_path: Path
) -> None:
    path = tmp_path / "external.onnx"
    tensor = onnx_model.graph.initializer[0]
    onnx.external_data_helper.set_external_data(tensor, "../outside.bin")
    tensor.ClearField("raw_data")
    path.write_bytes(onnx_model.SerializeToString())
    target = tmp_path / "existing.luml"
    target.write_bytes(b"existing artifact")
    with pytest.raises(ValueError, match="not a path inside"):
        save_onnx(path, path=str(target))
    assert target.read_bytes() == b"existing artifact"


def test_non_tensor_type(onnx_model: ModelProto, tmp_path: Path) -> None:
    onnx_model.graph.input[0].type.CopyFrom(
        helper.make_sequence_type_proto(
            helper.make_tensor_type_proto(TensorProto.FLOAT, [2])
        )
    )
    with pytest.raises(ValueError, match="unsupported.*type"):
        save_onnx(onnx_model, path=str(tmp_path / "sequence.luml"))


def test_modelproto_external_reference_is_not_written(
    onnx_model: ModelProto, tmp_path: Path
) -> None:
    external = tmp_path / "must-not-be-written.bin"
    onnx.external_data_helper.set_external_data(
        onnx_model.graph.initializer[0], str(external)
    )
    original = onnx_model.SerializeToString()
    with pytest.raises(ValueError, match="not a path inside"):
        save_onnx(onnx_model, path=str(tmp_path / "bad.luml"))
    assert onnx_model.SerializeToString() == original
    assert not external.exists()


def test_model_the_runtime_cannot_load_preserves_output(
    onnx_model: ModelProto, tmp_path: Path
) -> None:
    onnx_model.ir_version = 999
    target = tmp_path / "existing.luml"
    target.write_bytes(b"existing artifact")
    with pytest.raises(ValueError, match="cannot load the model"):
        save_onnx(onnx_model, path=str(target))
    assert target.read_bytes() == b"existing artifact"


def test_make_model_defaults_run_or_are_rejected(tmp_path: Path) -> None:
    # onnx may default to a newer IR version and opset than the runtime reads
    model = helper.make_model(
        helper.make_graph(
            [helper.make_node("Identity", ["x"], ["y"])],
            "identity",
            [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["batch"])],
            [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["batch"])],
        )
    )
    path = str(tmp_path / "defaults.luml")
    try:
        ort.InferenceSession(model.SerializeToString())
    except Exception:  # noqa: BLE001
        with pytest.raises(ValueError, match="cannot load the model"):
            save_onnx(model, path=path)
        return
    ref = save_onnx(model, path=path)
    result = Runtime(ref.path).compute({"x": [1.0]}, dynamic_attributes={})
    np.testing.assert_array_equal(result["y"], [1.0])


@pytest.mark.parametrize("version", ["1.31.1", "1.32.0"])
def test_cuda13_builds_after_1_30(
    onnx_model: ModelProto,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
) -> None:
    monkeypatch.setattr(ort, "__version__", version)
    ref = save_onnx(onnx_model, path=str(tmp_path / "cuda13.luml"), cuda_runtime="13.0")
    assert "luml.ai::cuda_runtime_13_0:v1" in ref.get_manifest()["producer_tags"]
    with pytest.raises(ValueError, match="CUDA runtime"):
        save_onnx(onnx_model, path=str(tmp_path / "bad.luml"), cuda_runtime="12.8")


def test_unknown_runtime_declares_cuda_unchecked(
    onnx_model: ModelProto, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ort, "__version__", "1.40.0")
    with pytest.warns(UserWarning, match="declared unchecked"):
        ref = save_onnx(
            onnx_model, path=str(tmp_path / "new.luml"), cuda_runtime="14.0"
        )
    assert "luml.ai::cuda_runtime_14_0:v1" in ref.get_manifest()["producer_tags"]


def test_negative_dimension_is_dynamic(tmp_path: Path) -> None:
    model = helper.make_model(
        helper.make_graph(
            [helper.make_node("Identity", ["x"], ["y"])],
            "identity",
            [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 2])],
            [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 2])],
        ),
        opset_imports=[helper.make_opsetid("", 18)],
        ir_version=10,
    )
    for value in (model.graph.input[0], model.graph.output[0]):
        value.type.tensor_type.shape.dim[0].dim_value = -1
    ref = save_onnx(model, path=str(tmp_path / "negative.luml"))
    assert ref.get_manifest()["inputs"][0]["shape"] == ["?", 2]
    values = [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]
    np.testing.assert_array_equal(
        Runtime(ref.path).compute({"x": values}, dynamic_attributes={})["y"], values
    )


def test_output_with_the_name_of_an_input_is_renamed(tmp_path: Path) -> None:
    value = helper.make_tensor_value_info
    model = helper.make_model(
        helper.make_graph(
            [helper.make_node("Neg", ["x"], ["y"])],
            "passthrough",
            [value("x", TensorProto.FLOAT, ["batch"])],
            [value("y", TensorProto.FLOAT, ["batch"])]
            + [value("x", TensorProto.FLOAT, ["batch"])],
        ),
        opset_imports=[helper.make_opsetid("", 18)],
        ir_version=10,
    )
    ref = save_onnx(model, path=str(tmp_path / "passthrough.luml"))
    assert [spec["name"] for spec in ref.get_manifest()["outputs"]] == [
        "y",
        "x_output",
    ]
    result = Runtime(ref.path).compute({"x": [1.0, 2.0]}, dynamic_attributes={})
    np.testing.assert_array_equal(result["y"], [-1.0, -2.0])
    np.testing.assert_array_equal(result["x_output"], [1.0, 2.0])
