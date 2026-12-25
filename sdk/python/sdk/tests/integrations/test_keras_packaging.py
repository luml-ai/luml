import importlib
import json
import os
import subprocess
import sys
import tarfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from fnnx.envs.uv import UvEnvManager
from fnnx.runtime import Runtime

from luml.artifacts.model import ModelReference
from luml.experiments.tracker import ExperimentTracker
from tests.conftest import LocalProject
from tests.integrations._utils import _bundled

keras = pytest.importorskip("keras")
from luml.integrations.keras import save_keras  # noqa: E402
from luml.integrations.keras.packaging._templates.pyfunc import (  # noqa: E402
    KerasFunc,
    configure_device,
)

pytest_plugins = ["tests.integrations._keras_fixtures"]
BACKEND = keras.backend.backend()
SAMPLE = np.array([[1, 2], [3, 4]], dtype=np.float32)


def _fresh(ref: ModelReference, expected: np.ndarray, device: str = "cpu") -> None:
    with tarfile.open(ref.path) as archive:
        file = archive.extractfile("env.json")
        assert file
        env = json.load(file)["python3::conda_pip"]
    assert env["python_version"].startswith(
        f"{sys.version_info.major}.{sys.version_info.minor}."
    )
    deps = env["dependencies"]
    packages = {"keras", "fnnx", "cloudpickle", "numpy", BACKEND}
    if BACKEND == "jax":
        packages.add("scipy")
    cuda_deps = [d for d in deps if d.get("condition")]
    deps = [d for d in deps if not d.get("condition")]
    cuda_extra = {"tensorflow": "and-cuda", "jax": "cuda12"}.get(BACKEND)
    if cuda_extra:
        version = importlib.import_module(BACKEND).__version__.split("+")[0]
        (cuda_dep,) = cuda_deps
        assert cuda_dep["package"] == f"{BACKEND}[{cuda_extra}]=={version}"
        assert cuda_dep["condition"]["accelerator"] == ["cuda"]
    else:
        assert not cuda_deps
    assert len(deps) == len(packages)
    assert {d["package"] for d in deps} == {
        f"{name}=={importlib.import_module(name).__version__.split('+')[0]}"
        for name in packages
    }
    for dep in deps:
        assert not dep.get("extra_pip_args")
        if device == "cuda" and dep["package"].startswith("torch=="):
            import torch

            build = torch.version.cuda.replace(".", "")
            dep["extra_pip_args"] = (
                f"--extra-index-url https://download.pytorch.org/whl/cu{build}"
            )
    script = """
import json, sys
from importlib.util import find_spec
from fnnx.runtime import Runtime
import numpy as np

path, backend, device, sample, expected = sys.argv[1:]
for other in {"tensorflow", "torch", "jax"} - {backend}:
    assert find_spec(other) is None, other
runtime = Runtime(path, device_map=device)
result = runtime.compute({"input": np.array(json.loads(sample))}, {})
import keras
assert keras.backend.backend() == backend
if backend == "tensorflow":
    import tensorflow as tf
    gpus = tf.config.get_visible_devices("GPU")
    assert bool(gpus) == (device == "cuda")
    assert all(tf.config.experimental.get_memory_growth(gpu) for gpu in gpus)
np.testing.assert_allclose(result["output"], json.loads(expected), rtol=1e-5)
"""
    command = UvEnvManager(env, device).python_cmd(
        [
            "-c",
            script,
            ref.path,
            BACKEND,
            device,
            json.dumps(SAMPLE.tolist()),
            json.dumps(expected.tolist()),
        ]
    )
    subprocess.run(
        command,
        check=True,
        env={**os.environ, "KERAS_BACKEND": "unset", "CHECK_DEVICE": device},
    )


def test_local_layer_fresh_environment(
    keras_project: LocalProject, keras_path: str
) -> None:
    layer = keras_project.load("local_keras").Scale()
    model = keras.Sequential([keras.Input((2,)), keras.Sequential([layer])])
    layer.scale.assign([2.0, 3.0])
    expected = keras.ops.convert_to_numpy(model(SAMPLE))
    assert ExperimentTracker._detect_flavor(model) == "keras"
    ref = ExperimentTracker._save_model_with_flavor(
        model, SAMPLE, "keras", path=keras_path
    )
    assert isinstance(ref, ModelReference)
    assert "local_keras.py" in _bundled(ref.path)
    tags = ref.get_manifest()["producer_tags"]
    assert "luml.ai::keras:v1" in tags
    assert not any("::accelerator_" in tag for tag in tags)
    keras_project.remove()
    _fresh(ref, expected)


def test_script_custom_objects(keras_project: LocalProject, keras_path: str) -> None:
    script = keras_project.run_as_main("train.py")
    model = script.model
    expected = keras.ops.convert_to_numpy(model(SAMPLE))
    weights = model.get_weights()
    ref = save_keras(model, SAMPLE, path=keras_path)
    assert model.loss is script.custom_loss
    for before, after in zip(weights, model.get_weights(), strict=True):
        np.testing.assert_array_equal(before, after)
    assert "train.py" not in _bundled(ref.path)
    keras_project.remove()
    _fresh(ref, expected)


def test_unresolved_object(local_project: LocalProject, keras_path: str) -> None:
    def hidden(x: object) -> object:
        return keras.ops.square(x)

    class Indirect(keras.layers.Layer):
        def __init__(self, fn: object, **kwargs) -> None:
            super().__init__(**kwargs)
            self.functions = [
                keras.saving.deserialize_keras_object(fn)
                if isinstance(fn, dict)
                else fn
            ]

        def call(self, x: object) -> object:
            return self.functions[0](x)

        def get_config(self) -> dict:
            return {**super().get_config(), "fn": self.functions[0]}

    model = keras.Sequential([keras.Input((2,)), Indirect(hidden)])
    with pytest.raises(ValueError, match="hidden.*custom_objects"):
        save_keras(model, SAMPLE, path=keras_path)
    assert not Path(keras_path).exists()
    ref = save_keras(model, SAMPLE, custom_objects={"hidden": hidden}, path=keras_path)
    actual = Runtime(ref.path).compute({"input": SAMPLE}, {})
    np.testing.assert_allclose(actual["output"], SAMPLE**2)


def test_custom_object_missing_from_config(
    keras_path: str, local_project: LocalProject
) -> None:
    def my_fn(x: object) -> object:
        return keras.ops.square(x)

    class ByName(keras.layers.Layer):
        def __init__(self, fn: str, **kwargs) -> None:
            super().__init__(**kwargs)
            self.fn = fn
            self.functions = [keras.activations.deserialize(fn)]

        def call(self, x: object) -> object:
            return self.functions[0](x)

        def get_config(self) -> dict:
            return {**super().get_config(), "fn": self.fn}

    custom_objects = {"my_fn": my_fn}
    with keras.saving.custom_object_scope(custom_objects):
        model = keras.Sequential([keras.Input((2,)), ByName("my_fn")])
    ref = save_keras(model, SAMPLE, custom_objects=custom_objects, path=keras_path)
    actual = Runtime(ref.path).compute({"input": SAMPLE}, {})
    np.testing.assert_allclose(actual["output"], SAMPLE**2)


def test_unpicklable_custom_object(
    keras_path: str, local_project: LocalProject
) -> None:
    model = keras.Sequential([keras.Input((2,)), keras.layers.Dense(1)])
    custom_objects = {"fine": len, "broken": threading.Lock()}
    with pytest.raises(ValueError, match=r"custom_objects: \['broken'\]") as error:
        save_keras(model, SAMPLE, custom_objects=custom_objects, path=keras_path)
    assert isinstance(error.value.__cause__, TypeError)
    assert not Path(keras_path).exists()


def test_ambiguous_layers(keras_path: str, local_project: LocalProject) -> None:
    def scale(factor: int) -> keras.layers.Layer:
        class Scale(keras.layers.Layer):
            def call(self, x: object) -> object:
                return x * factor

        return Scale()

    model = keras.Sequential([keras.Input((2,)), scale(2), scale(3)])
    with pytest.raises(ValueError, match="Scale.*custom_objects"):
        save_keras(model, SAMPLE, path=keras_path)
    assert not Path(keras_path).exists()


def test_explicit_registered_override(
    keras_path: str, local_project: LocalProject
) -> None:
    class FirstColumn(keras.layers.Layer):
        def call(self, x: object) -> object:
            return x[:, :1]

    with patch.dict(keras.saving.get_custom_objects()):

        @keras.saving.register_keras_serializable()
        class KeepColumns(keras.layers.Layer):
            def call(self, x: object) -> object:
                return x

        model = keras.Sequential([keras.Input((2,)), KeepColumns()])
        key = "Custom>KeepColumns"
        ref = save_keras(
            model, SAMPLE, custom_objects={key: FirstColumn}, path=keras_path
        )
        assert ref.get_manifest()["outputs"][0]["shape"] == ["batch", 1]
        result = Runtime(ref.path).compute({"input": SAMPLE}, {})
        np.testing.assert_array_equal(result["output"], SAMPLE[:, :1])
        assert keras.saving.get_registered_object(key) is KeepColumns
    _fresh(ref, SAMPLE[:, :1])


def test_custom_function_named_like_builtin(
    keras_path: str, local_project: LocalProject
) -> None:
    def relu(v: object) -> object:
        return keras.ops.relu6(v)

    layer = keras.layers.Dense(2, activation=relu, kernel_initializer="ones")
    model = keras.Sequential([keras.Input((2,)), layer])
    # Keras before 3.16 writes the bare name, which reloads as the built-in
    config = {**layer.get_config(), "activation": "relu"}
    with (
        patch.object(layer, "get_config", return_value=config),
        pytest.raises(ValueError, match="does not reproduce.*built-in"),
    ):
        save_keras(model, SAMPLE * 10, path=keras_path)
    assert not Path(keras_path).exists()


def test_incomplete_config(keras_path: str, local_project: LocalProject) -> None:
    class Scale(keras.layers.Layer):
        def __init__(self, factor: int = 1, **kwargs) -> None:
            super().__init__(**kwargs)
            self.factor = factor

        def call(self, x: object) -> object:
            return x * self.factor

        def get_config(self) -> dict:
            return super().get_config()

    model = keras.Sequential([keras.Input((2,)), Scale(3)])
    with pytest.raises(ValueError, match="does not reproduce.*get_config"):
        save_keras(model, SAMPLE, path=keras_path)
    assert not Path(keras_path).exists()


@pytest.mark.parametrize("seeded", [True, False])
def test_random_inference(
    seeded: bool, keras_path: str, local_project: LocalProject
) -> None:
    class Noise(keras.layers.Layer):
        def __init__(self, **kwargs) -> None:
            super().__init__(**kwargs)
            self.generator = keras.random.SeedGenerator(1) if seeded else None

        def call(self, x: object) -> object:
            return x + keras.random.normal((2,), seed=self.generator)

        def compute_output_spec(self, x: keras.KerasTensor) -> keras.KerasTensor:
            return keras.KerasTensor(x.shape, x.dtype)

    model = keras.Sequential([keras.Input((2,)), Noise()])
    before = [keras.ops.convert_to_numpy(v) for v in model.variables]
    ref = save_keras(model, SAMPLE, path=keras_path)
    assert ref.get_manifest()["outputs"][0]["shape"] == ["batch", 2]
    for old, new in zip(before, model.variables, strict=True):
        np.testing.assert_array_equal(old, keras.ops.convert_to_numpy(new))


@pytest.mark.parametrize("source", ["unseeded_dropout", "advanced_seed"])
def test_random_inference_from_different_seed_state(
    source: str, keras_path: str, local_project: LocalProject
) -> None:
    class Noise(keras.layers.Layer):
        def __init__(self, **kwargs) -> None:
            super().__init__(**kwargs)
            self.generator = keras.random.SeedGenerator(1)

        def call(self, x: object) -> object:
            return x + keras.random.normal((32,), seed=self.generator)

    # wide enough for two random dropout masks to always differ
    sample = np.ones((2, 32), dtype=np.float32)
    inputs = keras.Input((32,))
    if source == "unseeded_dropout":
        outputs = keras.layers.Dropout(0.5)(inputs, training=True)
    else:
        outputs = Noise()(inputs)
    model = keras.Model(inputs, outputs)
    if source == "advanced_seed":
        model(sample)
    before = [keras.ops.convert_to_numpy(v) for v in model.variables]
    ref = save_keras(model, sample, path=keras_path)
    assert ref.get_manifest()["outputs"][0]["shape"] == ["batch", 32]
    for old, new in zip(before, model.variables, strict=True):
        np.testing.assert_array_equal(old, keras.ops.convert_to_numpy(new))


def test_mixed_bfloat16(keras_path: str, local_project: LocalProject) -> None:
    layer = keras.layers.Dense(1, kernel_initializer="ones", dtype="mixed_bfloat16")
    model = keras.Sequential([keras.Input((2,)), layer])
    ref = save_keras(model, SAMPLE, path=keras_path)
    assert ref.get_manifest()["outputs"][0]["dtype"] == "Array[float]"
    result = Runtime(ref.path).compute({"input": SAMPLE}, {})
    np.testing.assert_array_equal(result["output"], SAMPLE.sum(axis=1, keepdims=True))


def test_backend_conflict() -> None:
    other = "jax" if BACKEND == "torch" else "torch"
    context = SimpleNamespace(accelerator="cpu", get_value=lambda key: other)
    with pytest.raises(ValueError, match="already imported.*backend"):
        KerasFunc(context).warmup()


def test_no_gpu() -> None:
    context = SimpleNamespace(
        accelerator=SimpleNamespace(accelerator="cuda"), get_value=lambda key: BACKEND
    )
    no_gpu = {
        "torch": patch("torch.cuda.is_available", return_value=False),
        "tensorflow": patch("tensorflow.config.get_visible_devices", return_value=[]),
        "jax": patch("jax.devices", side_effect=RuntimeError("no GPU")),
    }
    with no_gpu[BACKEND], pytest.raises(ValueError, match="CUDA.*environment.*GPU"):
        KerasFunc(context).warmup()


@pytest.mark.skipif(BACKEND != "tensorflow", reason="requires TensorFlow")
@pytest.mark.parametrize("device", ["cpu", "cuda"])
def test_initialized_tensorflow(device: str) -> None:
    error = RuntimeError("cannot be modified after being initialized")
    with (
        patch("tensorflow.config.get_visible_devices", return_value=["GPU:0"]),
        patch(
            "tensorflow.config.set_visible_devices", side_effect=error
        ) as set_visible,
        patch(
            "tensorflow.config.experimental.set_memory_growth", side_effect=error
        ) as set_growth,
    ):
        configure_device("tensorflow", device)
    assert set_visible.called == (device == "cpu")
    assert set_growth.called == (device == "cuda")


@pytest.mark.parametrize("device", ["cuda:0", "gpu", None, "CPU"])
def test_invalid_device(device: object) -> None:
    with pytest.raises(ValueError, match="cpu.*cuda"):
        KerasFunc(SimpleNamespace(accelerator=device)).warmup()


@pytest.mark.parametrize("style", ["tuple", "mapping"])
def test_batched_schema(
    style: str, keras_path: str, local_project: LocalProject
) -> None:
    x, y = keras.Input((2,), name="x"), keras.Input((2,), name="y")
    mapping = style == "mapping"
    model = keras.Model(
        {"x": x, "y": y} if mapping else (x, y), [x + y, keras.ops.greater(x, y)]
    )
    inputs = {"x": SAMPLE, "y": SAMPLE} if mapping else (SAMPLE, SAMPLE)
    ref = save_keras(model, inputs, path=keras_path)
    manifest = ref.get_manifest()
    assert [item["shape"] for item in manifest["inputs"]] == [["batch", 2]] * 2
    assert [item["dtype"] for item in manifest["outputs"]] == [
        "Array[float]",
        "Array[bool]",
    ]
    values = {item["name"]: SAMPLE[:1] for item in manifest["inputs"]}
    result = Runtime(ref.path).compute(values, {})
    np.testing.assert_array_equal(result["output_0"], SAMPLE[:1] * 2)
    np.testing.assert_array_equal(result["output_1"], False)


@pytest.mark.parametrize("sample", [np.array(2), SAMPLE[:0], (SAMPLE, SAMPLE[:1])])
def test_bad_batch(sample: object, keras_path: str) -> None:
    model = keras.Sequential([keras.Input((2,)), keras.layers.Dense(1)])
    with pytest.raises(ValueError, match="batch"):
        save_keras(model, sample, path=keras_path)


def test_incompatible_sample_preserves_output(
    keras_path: str, local_project: LocalProject
) -> None:
    model = keras.Sequential([keras.Input((2,)), keras.layers.Dense(1)])
    target = Path(keras_path)
    target.write_bytes(b"existing")
    with pytest.raises(ValueError, match="shape|axis"):
        save_keras(model, SAMPLE[:, :1], path=keras_path)
    assert target.read_bytes() == b"existing"


@pytest.mark.gpu
@pytest.mark.parametrize("source", ["cpu", "cuda"])
def test_device_roundtrip(
    source: str,
    keras_project: LocalProject,
    keras_path: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # leave GPU memory for the fresh worker
    monkeypatch.setenv("XLA_PYTHON_CLIENT_PREALLOCATE", "false")
    backend = importlib.import_module(BACKEND)
    if BACKEND == "tensorflow":
        available = backend.config.list_physical_devices("GPU")
        for gpu in available:
            backend.config.experimental.set_memory_growth(gpu, True)
    elif BACKEND == "torch":
        available = backend.cuda.is_available()
    else:
        available = any(d.platform == "gpu" for d in backend.devices())
    if not available:
        pytest.skip("requires a GPU")
    layer = keras_project.load("local_keras").Scale
    monkeypatch.setenv("CHECK_DEVICE", source)
    with keras.device("gpu:0" if source == "cuda" else "cpu"):
        model = keras.Sequential([keras.Input((2,)), layer()])
        sample = keras.ops.convert_to_tensor(SAMPLE)
        expected = keras.ops.convert_to_numpy(model(sample, training=False))
        ref = save_keras(model, sample, path=keras_path)
        np.testing.assert_allclose(
            keras.ops.convert_to_numpy(model(sample, training=False)), expected
        )
    keras_project.remove()
    for target in ("cpu", "cuda"):
        _fresh(ref, expected, target)
