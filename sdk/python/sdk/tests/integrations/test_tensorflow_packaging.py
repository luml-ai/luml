import json
import shutil
import subprocess
import tarfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fnnx
import numpy as np
import pytest
from fnnx.envs.uv import UvEnvManager
from fnnx.runtime import Runtime

from luml.artifacts.model import ModelReference
from luml.experiments.tracker import ExperimentTracker
from tests.conftest import LocalProject
from tests.integrations._utils import _bundled

tf = pytest.importorskip("tensorflow")
from luml.integrations.tensorflow import save_tensorflow  # noqa: E402
from luml.integrations.tensorflow.packaging._templates.pyfunc import (  # noqa: E402
    TensorFlowFunc,
)

pytest_plugins = ["tests.integrations._tensorflow_fixtures"]
SAMPLE = np.array([[1, 2], [3, 4]], dtype=np.float32)


@pytest.fixture(scope="module", autouse=True)
def _enable_memory_growth() -> None:
    # leave GPU memory for the fresh worker
    for gpu in tf.config.list_physical_devices("GPU"):
        tf.config.experimental.set_memory_growth(gpu, True)


def _fresh(
    ref: ModelReference,
    expected: np.ndarray,
    device: str = "cpu",
    output: str = "output_0",
) -> None:
    with tarfile.open(ref.path) as archive:
        file = archive.extractfile("env.json")
        assert file
        env = json.load(file)["python3::conda_pip"]
    deps = env["dependencies"]
    assert len(deps) == 3
    assert {d["package"] for d in deps} == {
        f"fnnx=={fnnx.__version__}",
        f"numpy=={np.__version__}",
        f"tensorflow=={tf.__version__.split('+')[0]}",
    }
    for dep in deps:
        assert not dep.get("condition")
        assert not dep.get("extra_pip_args")
        if device == "cuda" and dep["package"].startswith("tensorflow=="):
            dep["package"] = dep["package"].replace(
                "tensorflow", "tensorflow[and-cuda]"
            )
    script = """
import json, sys
from importlib.util import find_spec
from fnnx.runtime import Runtime
import numpy as np
import tensorflow as tf

path, device, sample, output, expected = sys.argv[1:]
assert find_spec("local_tf") is None
assert find_spec("luml") is None
assert find_spec("tf_keras") is None
runtime = Runtime(path, device_map=device)
gpus = tf.config.get_visible_devices("GPU")
assert bool(gpus) == (device == "cuda")
assert all(tf.config.experimental.get_memory_growth(gpu) for gpu in gpus)
variables = runtime.handler.vrt.pyfunc.signature.variables
assert variables
for v in variables:
    assert ("GPU" in v.device) == (device == "cuda"), v.device
for batch in (1, 2):
    x = np.array(json.loads(sample), np.float32)[:batch]
    result = runtime.compute({"x": x}, {})[output]
    assert isinstance(result, np.ndarray)
    np.testing.assert_allclose(result, json.loads(expected)[:batch], rtol=1e-5)
"""
    command = UvEnvManager(env, device).python_cmd(
        [
            "-c",
            script,
            ref.path,
            device,
            json.dumps(SAMPLE.tolist()),
            output,
            json.dumps(expected.tolist()),
        ]
    )
    subprocess.run(command, cwd=Path(ref.path).parent, check=True)


def test_local_module_on_cpu(
    tensorflow_project: LocalProject, tensorflow_path: str
) -> None:
    with tf.device("/CPU:0"):
        model = tensorflow_project.load("local_tf").Linear("/GPU:0")
        expected = model(SAMPLE).numpy()
        ref = ExperimentTracker._save_model_with_flavor(
            model, SAMPLE, "tensorflow", path=tensorflow_path
        )
    assert isinstance(ref, ModelReference)
    assert not _bundled(ref.path)
    tags = ref.get_manifest()["producer_tags"]
    assert "luml.ai::tensorflow:v1" in tags
    assert "luml.ai::kind_tabular:v1" in tags
    assert not any("::accelerator_" in tag for tag in tags)
    tensorflow_project.remove()
    _fresh(ref, expected)


def test_flavors() -> None:
    assert ExperimentTracker._detect_flavor(tf.Module()) == "tensorflow"
    assert ExperimentTracker._detect_flavor(tf.keras.Sequential()) == "keras"


def test_legacy_keras_directory(tmp_path: Path, tensorflow_path: str) -> None:
    import tf_keras

    model = tf_keras.Sequential(
        [
            tf_keras.Input((2,), name="x"),
            tf_keras.layers.Dense(1, kernel_initializer="ones", name="score"),
        ]
    )
    directory = tmp_path / "export"
    model.save(str(directory), include_optimizer=False)
    ref = save_tensorflow(directory, path=tensorflow_path)
    shutil.rmtree(directory)
    _fresh(ref, model(SAMPLE).numpy(), output="score")


@pytest.mark.parametrize("from_directory", [True, False])
def test_named_signature(
    from_directory: bool, tmp_path: Path, tensorflow_path: str
) -> None:
    class Pair(tf.Module):
        @tf.function(
            input_signature=[
                tf.TensorSpec([None, 2], tf.float32),
                tf.TensorSpec([None], tf.int64),
            ]
        )
        def combine(self, x: tf.Tensor, y: tf.Tensor) -> dict:
            return {"values": x + tf.cast(y[:, None], x.dtype), "count": tf.size(y)}

    directory = tmp_path / "export"
    model = Pair()
    tf.saved_model.save(model, directory, signatures={"combine": model.combine})
    source = directory if from_directory else tf.saved_model.load(directory)
    ref = save_tensorflow(source, signature="combine", path=tensorflow_path)
    manifest = ref.get_manifest()
    assert {i["name"]: (i["dtype"], i["shape"]) for i in manifest["inputs"]} == {
        "x": ("Array[float32]", ["batch", 2]),
        "y": ("Array[int64]", ["batch"]),
    }
    assert {i["name"]: (i["dtype"], i["shape"]) for i in manifest["outputs"]} == {
        "values": ("Array[float32]", ["batch", 2]),
        "count": ("Array[int32]", []),
    }
    result = Runtime(ref.path).compute({"x": SAMPLE, "y": np.array([3, 4])}, {})
    np.testing.assert_array_equal(result["values"], [[4, 5], [7, 8]])
    assert isinstance(result["count"], np.ndarray)
    assert result["count"].shape == ()
    assert result["count"] == 2


def test_trace_function_does_not_run_on_caller(tensorflow_path: str) -> None:
    class Stateful(tf.Module):
        def __init__(self) -> None:
            self.calls = tf.Variable(0)

        @tf.function
        def predict(self, x: tf.Tensor, y: tf.Tensor) -> tuple:
            self.calls.assign_add(1)
            return x - y, self.calls.read_value()

    model = Stateful()
    ref = save_tensorflow(
        model, {"x": SAMPLE, "y": SAMPLE}, function=model.predict, path=tensorflow_path
    )
    assert model.calls.numpy() == 0
    result = Runtime(ref.path).compute({"x": SAMPLE, "y": SAMPLE[:1]}, {})
    np.testing.assert_array_equal(result["output_0"], SAMPLE - SAMPLE[:1])
    assert result["output_1"] == 1


@pytest.mark.parametrize("directory", [True, False])
def test_no_signature(directory: bool, tmp_path: Path, tensorflow_path: str) -> None:
    model = tf.Module()
    if directory:
        tf.saved_model.save(model, tmp_path / "empty")
        model = str(tmp_path / "empty")
    with pytest.raises(ValueError, match="signature.*inputs"):
        save_tensorflow(model, path=tensorflow_path)


@pytest.mark.parametrize("op", [tf.py_function, tf.numpy_function])
def test_python_callback(op: object, tensorflow_path: str) -> None:
    class Callback(tf.Module):
        @tf.function
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            return op(lambda v: v, [x], tf.float32)

    with pytest.raises(ValueError, match="py_function"):
        save_tensorflow(Callback(), SAMPLE, path=tensorflow_path)
    assert not Path(tensorflow_path).exists()


def test_checks_sample_before_writing(tensorflow_path: str) -> None:
    class Positive(tf.Module):
        @tf.function
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            tf.debugging.assert_positive(x)
            return x

    path = Path(tensorflow_path)
    path.write_bytes(b"existing")
    with pytest.raises(tf.errors.InvalidArgumentError, match="positive"):
        save_tensorflow(Positive(), -SAMPLE, path=tensorflow_path)
    assert path.read_bytes() == b"existing"


def test_no_gpu() -> None:
    context = SimpleNamespace(accelerator=SimpleNamespace(accelerator="cuda"))
    with (
        patch("tensorflow.config.get_visible_devices", return_value=[]),
        pytest.raises(ValueError, match="CUDA.*environment.*GPU"),
    ):
        TensorFlowFunc(context).warmup()


@pytest.mark.parametrize("device", ["cuda:0", "gpu", None, "CPU"])
def test_invalid_device(device: object) -> None:
    with pytest.raises(ValueError, match="cpu.*cuda"):
        TensorFlowFunc(SimpleNamespace(accelerator=device)).warmup()


@pytest.mark.gpu
@pytest.mark.parametrize("source", ["cpu", "cuda"])
def test_device_roundtrip(
    source: str, tensorflow_project: LocalProject, tensorflow_path: str
) -> None:
    gpus = tf.config.list_physical_devices("GPU")
    if not gpus:
        pytest.skip("requires a GPU")
    with tf.device("/GPU:0" if source == "cuda" else "/CPU:0"):
        model = tensorflow_project.load("local_tf").Linear(
            "/CPU:0" if source == "cpu" else None
        )
        assert ("GPU" in model.weight.device) == (source == "cuda")
        expected = model(SAMPLE).numpy()
        ref = save_tensorflow(model, SAMPLE, path=tensorflow_path)
    tensorflow_project.remove()
    for target in ("cpu", "cuda"):
        _fresh(ref, expected, target)


@pytest.mark.parametrize("sample", [None, SAMPLE])
def test_implicit_signature(sample: np.ndarray | None, tensorflow_path: str) -> None:
    class Fixed(tf.Module):
        traces = 0

        @tf.function(input_signature=[tf.TensorSpec([2, None], tf.float32)])
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            self.traces += 1
            return x + 1

    model = Fixed()
    ref = save_tensorflow(model, sample, path=tensorflow_path)
    assert model.traces == 0
    assert ref.get_manifest()["inputs"][0]["shape"] == [2, "?"]


def test_implicit_method_with_sample(tensorflow_path: str) -> None:
    class Predictor(tf.Module):
        @tf.function(input_signature=[tf.TensorSpec([None, 2], tf.float32)])
        def predict(self, x: tf.Tensor) -> tf.Tensor:
            return x + 1

    ref = save_tensorflow(Predictor(), SAMPLE, path=tensorflow_path)
    result = Runtime(ref.path).compute({"x": SAMPLE}, {})
    np.testing.assert_array_equal(result["output_0"], SAMPLE + 1)


def test_trace_with_python_default(tensorflow_path: str) -> None:
    class Predictor(tf.Module):
        @tf.function
        def __call__(self, x: tf.Tensor, training: bool = False) -> tf.Tensor:
            return -x if training else x

    ref = save_tensorflow(Predictor(), SAMPLE, path=tensorflow_path)
    result = Runtime(ref.path).compute({"x": SAMPLE}, {})
    np.testing.assert_array_equal(result["output_0"], SAMPLE)


@pytest.mark.parametrize("explicit", [False, True])
def test_tracing_preserves_caller(explicit: bool, tensorflow_path: str) -> None:
    class Lazy(tf.Module):
        weight = None
        bias = 1

        def __deepcopy__(self, memo: dict) -> None:
            raise AssertionError("the model must not be copied")

        @tf.function
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            if self.weight is None:
                self.weight = tf.Variable(2.0)
            return self.weight * x + self.bias

    model = Lazy()
    function = model.__call__ if explicit else None
    ref = save_tensorflow(model, SAMPLE, function=function, path=tensorflow_path)
    assert model.variables == ()
    model.bias = 3
    np.testing.assert_array_equal(model(SAMPLE), 2 * SAMPLE + 3)
    result = Runtime(ref.path).compute({"x": SAMPLE}, {})
    np.testing.assert_array_equal(result["output_0"], 2 * SAMPLE + 1)


def test_tracing_lazy_child(tensorflow_path: str) -> None:
    class Layer(tf.Module):
        weight = None

        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            if self.weight is None:
                self.weight = tf.Variable(2.0)
            return self.weight * x

    class Parent(tf.Module):
        def __init__(self) -> None:
            self.layer = Layer()

        @tf.function
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            return self.layer(x)

    model = Parent()
    ref = save_tensorflow(model, SAMPLE, path=tensorflow_path)
    assert model.layer.weight is None
    result = Runtime(ref.path).compute({"x": SAMPLE}, {})
    np.testing.assert_array_equal(result["output_0"], 2 * SAMPLE)


@pytest.mark.parametrize("pretraced", [False, True])
@pytest.mark.parametrize("attached", [False, True])
def test_instance_function(
    attached: bool, pretraced: bool, tensorflow_path: str
) -> None:
    class Predictor(tf.Module):
        weight = None

        def _predict(self, x: tf.Tensor) -> tf.Tensor:
            if self.weight is None:
                self.weight = tf.Variable(2.0)
            return self.weight * x

    model = Predictor()
    predict = tf.function(model._predict)
    if attached:
        model.predict = predict
    if pretraced:
        predict(SAMPLE)
    weight = model.weight
    traces = predict.experimental_get_tracing_count()
    ref = save_tensorflow(model, SAMPLE, function=predict, path=tensorflow_path)
    assert model.weight is weight
    assert predict.experimental_get_tracing_count() == traces
    result = Runtime(ref.path).compute({"x": SAMPLE[:1]}, {})
    np.testing.assert_array_equal(result["output_0"], 2 * SAMPLE[:1])


@pytest.mark.parametrize("lazy", [False, True])
def test_closure_preserves_caller(lazy: bool, tensorflow_path: str) -> None:
    class Predictor(tf.Module):
        weight = None
        bias = 1

        def __init__(self) -> None:
            def predict(x: tf.Tensor) -> tf.Tensor:
                if self.weight is None:
                    self.weight = tf.Variable(2.0)
                return self.weight * x + self.bias

            self.predict = tf.function(predict if lazy else lambda x: x + self.bias)

    model = Predictor()
    ref = save_tensorflow(model, SAMPLE, function=model.predict, path=tensorflow_path)
    assert model.weight is None
    assert model.predict.experimental_get_tracing_count() == 0
    model.bias = 3
    expected = 2 * SAMPLE if lazy else SAMPLE
    np.testing.assert_array_equal(model.predict(SAMPLE), expected + 3)
    result = Runtime(ref.path).compute({"x": SAMPLE}, {})
    np.testing.assert_array_equal(result["output_0"], expected + 1)


@pytest.mark.parametrize("built", [False, True])
def test_dense_child(built: bool, tensorflow_path: str) -> None:
    class Parent(tf.Module):
        def __init__(self) -> None:
            self.layer = tf.keras.layers.Dense(1, kernel_initializer="ones")

        @tf.function
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            return self.layer(x)

    model = Parent()
    expected = SAMPLE.sum(axis=1, keepdims=True)
    if built:
        model.layer(SAMPLE)
        model.layer.bias.assign([1.0])
        expected += 1
    weights = model.layer.weights
    ref = save_tensorflow(model, SAMPLE, path=tensorflow_path)
    assert model.layer.built is built
    assert model.layer.weights == weights
    result = Runtime(ref.path).compute({"x": SAMPLE}, {})
    np.testing.assert_array_equal(result["output_0"], expected)


@pytest.mark.parametrize("base", [tf.Module, tf.train.Checkpoint])
def test_lazy_checkpoint_child(base: type, tensorflow_path: str) -> None:
    class Parent(base):
        def __init__(self) -> None:
            super().__init__()
            self.state = tf.train.Checkpoint()

        @tf.function
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            if not hasattr(self.state, "weight"):
                self.state.weight = tf.Variable(2.0)
            return self.state.weight * x

    model = Parent()
    ref = save_tensorflow(model, SAMPLE, path=tensorflow_path)
    assert not hasattr(model.state, "weight")
    result = Runtime(ref.path).compute({"x": SAMPLE}, {})
    np.testing.assert_array_equal(result["output_0"], 2 * SAMPLE)


def test_bad_sample_for_existing_signature(
    tmp_path: Path, tensorflow_path: str
) -> None:
    class Fixed(tf.Module):
        @tf.function(input_signature=[tf.TensorSpec([None, 3], tf.float32)])
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            return x + 1

    directory = tmp_path / "export"
    tf.saved_model.save(Fixed(), directory)
    with pytest.raises(ValueError, match="x.*shape"):
        save_tensorflow(directory, SAMPLE, path=tensorflow_path)


def test_trace_needs_batch(
    tensorflow_path: str, tensorflow_project: LocalProject
) -> None:
    model = tensorflow_project.load("local_tf").Linear()
    with pytest.raises(ValueError, match="batch"):
        save_tensorflow(model, np.array(1.0), path=tensorflow_path)


def test_directory_traced_from_inputs(tmp_path: Path, tensorflow_path: str) -> None:
    class Unserved(tf.Module):
        @tf.function(input_signature=[tf.TensorSpec([None, 2], tf.float32)])
        def __call__(self, x: tf.Tensor) -> tf.Tensor:
            return x + 1

    directory = tmp_path / "export"
    tf.saved_model.save(Unserved(), directory, signatures={})
    with pytest.raises(ValueError, match="signature.*inputs"):
        save_tensorflow(directory, path=tensorflow_path)
    ref = save_tensorflow(directory, SAMPLE, path=tensorflow_path)
    result = Runtime(ref.path).compute({"x": SAMPLE}, {})
    np.testing.assert_array_equal(result["output_0"], SAMPLE + 1)


def test_all_dependencies_remove_cpu_build(
    tensorflow_project: LocalProject, tensorflow_path: str
) -> None:
    model = tensorflow_project.load("local_tf").Linear()
    deps = ["tensorflow_cpu==2.22.0", "numpy==2.5.4"]
    with patch(
        "luml.integrations.tensorflow.packaging.find_dependencies",
        return_value=(deps, []),
    ):
        ref = save_tensorflow(
            model,
            SAMPLE,
            path=tensorflow_path,
            dependencies="all",
            extra_dependencies=["pandas"],
        )
    with tarfile.open(ref.path) as archive:
        file = archive.extractfile("env.json")
        assert file
        packages = json.load(file)["python3::conda_pip"]["dependencies"]
    assert {d["package"] for d in packages} == {
        f"tensorflow=={tf.__version__.split('+')[0]}",
        "numpy==2.5.4",
        "pandas",
    }
