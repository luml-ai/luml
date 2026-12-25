import asyncio
import json
import sys
import tarfile
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Literal
from unittest.mock import patch

import numpy as np
import pytest

# torch belongs to its own test job

torch = pytest.importorskip("torch")
from fnnx.handlers.local import LocalHandlerConfig  # noqa: E402
from fnnx.runtime import Runtime  # noqa: E402
from torch import nn  # noqa: E402

from luml.artifacts.model import ModelReference  # noqa: E402
from luml.experiments import _distributions  # noqa: E402
from luml.experiments.tracker import ExperimentTracker  # noqa: E402
from luml.integrations.torch import save_torch  # noqa: E402
from luml.integrations.torch.packaging._templates.pyfunc import (  # noqa: E402
    resolve_device,
)
from tests.conftest import LocalProject  # noqa: E402
from tests.integrations._utils import _bundled, _run  # noqa: E402

pytest_plugins = ["tests.integrations._torch_fixtures"]


class FixedDevice(nn.Module):
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + torch.ones(x.shape, device="cpu")


class FixedDeviceMatmul(nn.Module):
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x @ torch.ones((2, 2), device="cpu")


class DataDependent(nn.Module):
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x * 2 if x.sum().item() > 0 else x - 1


class DeviceAware(nn.Module):
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + torch.arange(x.shape[0], device=x.device).unsqueeze(1)


class ReusedOutput(nn.Module):
    def __init__(self, style: str) -> None:
        super().__init__()
        self.style = style
        self.register_buffer("output", torch.zeros(2, 2))

    def forward(self, x: torch.Tensor) -> torch.Tensor | tuple | dict:
        self.output.copy_(x)
        if self.style == "tuple":
            return self.output, self.output[:, :1]
        if self.style == "mapping":
            return {"scores": self.output, "first": self.output[:, :1]}
        return self.output


def _json(path: str, member: str) -> dict:
    with tarfile.open(path) as archive:
        file = archive.extractfile(member)
        assert file is not None
        return json.load(file)


def _saved_module(path: str, device: str = "cpu") -> nn.Module:
    with tarfile.open(path) as archive:
        member = next(name for name in archive.getnames() if name.endswith("model.pt"))
        file = archive.extractfile(member)
        assert file is not None
        return torch.load(file, map_location=device, weights_only=False)


def test_local_module_fresh_environment(
    torch_project: LocalProject,
    torch_module: ModuleType,
    artifact_path: str,
) -> None:
    model = torch_module.LocalModel()
    model.dropout.eval()
    flags = [module.training for module in model.modules()]
    sample = torch.ones(3, 2)
    expected = model(sample).detach().numpy()
    ref = save_torch(model, sample, path=artifact_path)
    assert [module.training for module in model.modules()] == flags
    assert all(value.device.type == "cpu" for value in model.parameters())
    assert "local_torch.py" in _bundled(ref.path)
    torch_project.remove()
    np.testing.assert_allclose(
        _run(ref.path, {"input": sample.numpy()})["output"], expected
    )


def test_script_class_fresh_environment(
    torch_project: LocalProject, artifact_path: str
) -> None:
    script = torch_project.run_as_main("training.py")
    ref = save_torch(
        script.ScriptModel(), np.ones((2, 2), dtype=np.float32), path=artifact_path
    )
    assert "training.py" not in _bundled(ref.path)
    torch_project.remove()
    np.testing.assert_allclose(
        _run(ref.path, {"input": np.ones((2, 2), dtype=np.float32)})["output"], 2
    )


def test_cuda_tags_load_on_cpu(
    torch_project: LocalProject, torch_module: ModuleType, artifact_path: str
) -> None:
    registry = list(torch.serialization._package_registry)
    try:
        torch.serialization.register_package(
            0, lambda storage: "cuda:0", lambda storage, location: None
        )
        ref = save_torch(
            torch_module.LocalModel(), torch.ones(2, 2), path=artifact_path
        )
    finally:
        torch.serialization._package_registry[:] = registry
    torch_project.remove()
    np.testing.assert_allclose(
        _run(ref.path, {"input": np.ones((2, 2), dtype=np.float32)})["output"],
        [[10, 14], [10, 14]],
    )


def test_meta_maps_entire_graph_and_preserves_tied_weights(
    torch_module: ModuleType, artifact_path: str, tmp_path: Path
) -> None:
    ref = save_torch(torch_module.LocalModel(), torch.ones(2, 2), path=artifact_path)
    copy = _saved_module(ref.path, "meta")
    assert copy.weight is copy.tied
    assert {
        copy.weight.device.type,
        copy.offset.device.type,
        copy.plain.device.type,
        copy.nested["values"][0].device.type,
    } == {"meta"}


@pytest.mark.parametrize("model", [FixedDevice(), FixedDeviceMatmul()])
def test_fixed_device_refused(
    model: nn.Module, torch_project: LocalProject, artifact_path: str
) -> None:
    with (
        patch.object(torch.cuda, "is_available", return_value=False),
        pytest.raises(ValueError, match="device of the input or.*parameter"),
    ):
        save_torch(model, torch.ones(2, 2), path=artifact_path)
    assert not Path(artifact_path).exists()


def test_inconclusive_meta_branch_saved(
    torch_project: LocalProject, artifact_path: str
) -> None:
    ref = save_torch(DataDependent(), torch.ones(2, 2), path=artifact_path)
    np.testing.assert_allclose(
        Runtime(ref.path).compute({"input": np.ones((2, 2), dtype=np.float32)}, {})[
            "output"
        ],
        2,
    )


@pytest.mark.parametrize("wrapper", ["parallel", "compiled"])
def test_wrappers_unwrapped(
    wrapper: str, torch_module: ModuleType, artifact_path: str, tmp_path: Path
) -> None:
    model = torch_module.LocalModel()
    wrapped = (
        nn.DataParallel(model)
        if wrapper == "parallel"
        else torch.compile(model, backend="eager")
    )
    ref = save_torch(wrapped, torch.ones(2, 2), path=artifact_path)
    assert type(_saved_module(ref.path)) is type(model)
    assert model.training


@pytest.mark.parametrize("accelerator", ["cpu", SimpleNamespace(accelerator="cpu")])
def test_context_shapes(accelerator: object) -> None:
    assert resolve_device(SimpleNamespace(accelerator=accelerator)) == "cpu"


@pytest.mark.parametrize("accelerator", ["cuda:1", "gpu", "auto", "mps", "CPU", None])
def test_invalid_devices(accelerator: object) -> None:
    with pytest.raises(ValueError, match="cpu.*cuda"):
        resolve_device(SimpleNamespace(accelerator=accelerator))


def test_unavailable_cuda() -> None:
    with (
        patch.object(torch.cuda, "is_available", return_value=False),
        pytest.raises(ValueError, match="CUDA.*available"),
    ):
        resolve_device(SimpleNamespace(accelerator=SimpleNamespace(accelerator="cuda")))


@pytest.mark.parametrize("version", ["2.15.0+cpu", "2.6.0+cu124"])
def test_public_versions_and_tags(
    version: str,
    torch_module: ModuleType,
    artifact_path: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(torch, "__version__", version)
    ref = save_torch(torch_module.LocalModel(), torch.ones(2, 2), path=artifact_path)
    env = _json(ref.path, "env.json")["python3::conda_pip"]
    serialized = json.dumps(env)
    assert f"torch=={version.split('+')[0]}" in serialized
    assert "+cpu" not in serialized
    assert "+cu124" not in serialized
    assert "cloudpickle==" in serialized
    assert "numpy==" in serialized
    manifest = _json(ref.path, "manifest.json")
    assert "luml.ai::torch:v1" in manifest["producer_tags"]
    assert not any("::accelerator_" in tag for tag in manifest["producer_tags"])
    assert env["python_version"].startswith(
        f"{sys.version_info.major}.{sys.version_info.minor}."
    )


def test_exported_fresh_environment(
    torch_project: LocalProject, artifact_path: str
) -> None:
    ref = save_torch(
        DeviceAware().eval(), torch.ones(2, 2), format="exported", path=artifact_path
    )
    torch_project.remove()
    for batch in (2, 3):
        sample = np.ones((batch, 2), dtype=np.float32)
        np.testing.assert_allclose(
            _run(ref.path, {"input": sample})["output"],
            sample + np.arange(batch)[:, None],
        )


@pytest.mark.parametrize("style", ["tuple", "mapping"])
@pytest.mark.parametrize("batch", [1, 2])
def test_exported_examples_do_not_retain_sample_values(
    style: str, batch: int, torch_project: LocalProject, artifact_path: str
) -> None:
    left = torch.full((batch, 2), 123.25)
    right = torch.full((batch, 2), 456.75)
    sample = (left, right) if style == "tuple" else {"left": left, "right": right}
    ref = save_torch(PairModel().eval(), sample, format="exported", path=artifact_path)
    with tarfile.open(ref.path) as archive:
        member = next(name for name in archive.getnames() if name.endswith("model.pt2"))
        file = archive.extractfile(member)
        assert file is not None
        program = torch.export.load(file)
    args, kwargs = program.example_inputs
    examples = args if style == "tuple" else tuple(kwargs.values())
    assert len(examples) == 2
    for example in examples:
        assert torch.count_nonzero(example) == 0
    torch.testing.assert_close(left, torch.full((batch, 2), 123.25))
    torch.testing.assert_close(right, torch.full((batch, 2), 456.75))
    module = program.module()
    result = module(left, right) if style == "tuple" else module(left=left, right=right)
    torch.testing.assert_close(result[0], left + right)


def test_exported_gates(torch_project: LocalProject, artifact_path: str) -> None:
    with pytest.raises(ValueError, match="eval"):
        save_torch(
            DeviceAware(), torch.ones(2, 2), format="exported", path=artifact_path
        )
    with pytest.raises(ValueError, match="export"):
        save_torch(
            DataDependent().eval(),
            torch.ones(2, 2),
            format="exported",
            path=artifact_path,
        )


def test_tracker_registration() -> None:
    assert ExperimentTracker._detect_flavor(nn.Linear(2, 2)) == "torch"


@pytest.mark.skipif(not torch.cuda.is_available(), reason="requires CUDA")
@pytest.mark.parametrize("model_format", ["module", "exported"])
def test_cuda_smoke(
    torch_project: LocalProject,
    torch_module: ModuleType,
    tmp_path: Path,
    model_format: str,
) -> None:
    for source in ("cpu", "cuda"):
        model = torch_module.LocalModel().eval().to(source)
        flags = [module.training for module in model.modules()]
        # plain tensor attributes deliberately require mapping during load
        model.plain = model.plain.to(source)
        model.nested["values"][0] = model.nested["values"][0].to(source)
        ref = save_torch(
            model,
            torch.ones(2, 2, device=source),
            path=str(tmp_path / f"{source}.luml"),
            format=model_format,
        )
        assert all(value.device.type == source for value in model.parameters())
        assert model.plain.device.type == source
        assert model.nested["values"][0].device.type == source
        assert [module.training for module in model.modules()] == flags
        for target in ("cpu", "cuda"):
            runtime = Runtime(ref.path, device_map=target)
            np.testing.assert_allclose(
                runtime.compute({"input": np.ones((2, 2), dtype=np.float32)}, {})[
                    "output"
                ],
                [[10, 14], [10, 14]],
            )


class PairModel(nn.Module):
    def forward(
        self, left: torch.Tensor, right: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor]:
        return left + right, left > right


class ExportMismatch(nn.Module):
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + 1 if torch.compiler.is_compiling() else x


class CpuFailure(nn.Module):
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        raise RuntimeError("sample cannot run")


@pytest.mark.parametrize("style", ["tuple", "mapping"])
@pytest.mark.parametrize("model_format", ["module", "exported"])
def test_structured_inputs_and_outputs(
    style: str, model_format: str, torch_project: LocalProject, artifact_path: str
) -> None:
    left = np.array([[1, 2], [3, 4]], dtype=np.int64)
    right = np.ones_like(left)
    sample = (left, right) if style == "tuple" else {"left": left, "right": right}
    # local test classes are available in-process; exported files need no code
    ref = save_torch(
        PairModel().eval(), sample, format=model_format, path=artifact_path
    )
    runtime_inputs = {"input_0": left, "input_1": right} if style == "tuple" else sample
    outputs = Runtime(ref.path).compute(runtime_inputs, {})
    np.testing.assert_array_equal(outputs["output_0"], left + right)
    np.testing.assert_array_equal(outputs["output_1"], left > right)
    manifest = _json(ref.path, "manifest.json")
    assert [value["shape"] for value in manifest["inputs"]] == [
        ["batch", 2],
        ["batch", 2],
    ]
    assert [value["dtype"] for value in manifest["outputs"]] == [
        "Array[int]",
        "Array[bool]",
    ]


def test_mapping_outputs_and_runtime_dtype(
    torch_project: LocalProject, artifact_path: str
) -> None:
    class MappingModel(nn.Module):
        def forward(self, x: torch.Tensor) -> dict:
            assert x.dtype == torch.float32
            return {"scores": x + 1}

    ref = save_torch(MappingModel(), torch.ones(2, 2), path=artifact_path)
    outputs = Runtime(ref.path).compute(
        {"input": np.ones((2, 2), dtype=np.float64)}, {}
    )
    np.testing.assert_allclose(outputs["scores"], 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("style", ["single", "tuple", "mapping"])
async def test_concurrent_requests_keep_reused_outputs(
    style: str, torch_project: LocalProject, artifact_path: str
) -> None:
    ref = save_torch(ReusedOutput(style), torch.ones(2, 2), path=artifact_path)
    runtime = Runtime(ref.path, handler_config=LocalHandlerConfig(n_workers=4))
    results = await asyncio.gather(
        *(
            runtime.compute_async({"input": np.full((2, 2), value)}, {})
            for value in range(1, 5)
        )
    )
    # delay serialization until overlapping requests have reused the model buffer
    for value, result in enumerate(results, start=1):
        serialized = json.dumps(
            {name: output.tolist() for name, output in result.items()}
        )
        for output in json.loads(serialized).values():
            np.testing.assert_array_equal(output, np.full(np.shape(output), value))


def test_cpu_failure_and_scriptmodule_refused(
    torch_project: LocalProject, artifact_path: str
) -> None:
    with pytest.raises(ValueError, match="run on CPU"):
        save_torch(CpuFailure(), torch.ones(2, 2), path=artifact_path)
    with pytest.raises(TypeError, match="ScriptModule"):
        save_torch(torch.jit.ScriptModule(), torch.ones(2, 2), path=artifact_path)


def test_exported_mismatch_refused(
    torch_project: LocalProject, artifact_path: str
) -> None:
    with pytest.raises(ValueError, match="matching outputs"):
        save_torch(
            ExportMismatch().eval(),
            torch.ones(2, 2),
            format="exported",
            path=artifact_path,
        )


@pytest.mark.parametrize("model", [FixedDevice(), FixedDeviceMatmul()])
def test_cuda_oom_uses_meta(
    model: nn.Module, torch_project: LocalProject, artifact_path: str
) -> None:
    from luml.integrations.torch import packaging

    original = packaging._run_copy
    devices = []

    def run_copy(path: str, sample: dict, style: str, device: str) -> dict:
        devices.append(device)
        if device == "cuda":
            raise torch.cuda.OutOfMemoryError("out of memory")
        return original(path, sample, style, device)

    with (
        patch.object(torch.cuda, "is_available", return_value=True),
        patch.object(packaging, "_run_copy", run_copy),
        pytest.raises(ValueError, match="device of the input"),
    ):
        save_torch(model, torch.ones(2, 2), path=artifact_path)
    assert devices == ["cpu", "cuda", "meta"]


@pytest.mark.parametrize(
    "diagnostic",
    [
        "Tensor on device cpu is not on the expected device meta!",
        "Expected all tensors to be on the same device, but found cpu and meta",
        "Unhandled FakeTensor Device Propagation for aten.mm.default, "
        "found two different devices meta, cpu",
    ],
)
def test_device_mismatch_diagnostics_refused(diagnostic: str) -> None:
    from luml.integrations.torch import packaging

    with (
        patch.object(torch.cuda, "is_available", return_value=False),
        patch.object(packaging, "_run_copy", side_effect=RuntimeError(diagnostic)),
        pytest.raises(ValueError, match="device of the input or.*parameter"),
    ):
        packaging._check_other_device("unused.pt", {}, "single")


@pytest.mark.parametrize(
    "inputs",
    [
        torch.tensor(1),
        torch.empty(0, 2),
        (),
        {"x": torch.ones(2, 2), "y": torch.ones(3, 2)},
    ],
)
def test_invalid_samples(inputs: object, artifact_path: str) -> None:
    with pytest.raises(ValueError, match="batch|nonempty"):
        save_torch(nn.Identity(), inputs, path=artifact_path)


def test_bfloat16_outputs_cross_numpy_boundary(
    torch_project: LocalProject, artifact_path: str
) -> None:
    model = nn.Linear(2, 2, bias=False, dtype=torch.bfloat16)
    with torch.no_grad():
        model.weight.fill_(2)
    sample = torch.ones(2, 2, dtype=torch.bfloat16)
    ref = save_torch(model, sample, path=artifact_path)
    result = Runtime(ref.path).compute({"input": np.ones((2, 2), dtype=np.float32)}, {})
    np.testing.assert_array_equal(
        result["output"], model(sample).detach().float().numpy()
    )


@pytest.mark.parametrize("packaging", ["module", "exported"])
def test_weights_summary(
    packaging: Literal["module", "exported"],
    torch_project: LocalProject,
    artifact_path: str,
    tmp_path: Path,
) -> None:
    model = nn.Sequential(nn.Linear(2, 1)).eval()
    model.register_buffer("offset", torch.ones(3))
    with torch.no_grad():
        model[0].weight.copy_(torch.tensor([[-2.0, 4.0]]))
        model[0].bias.fill_(0.25)

    ref = save_torch(model, torch.ones(2, 2), path=artifact_path, format=packaging)
    tag = "luml.ai::weights_summary:v1"
    assert tag not in ref.get_manifest()["producer_tags"]
    (entry,) = [item for item in ref.read().metadata if tag in item.producer_tags]
    summary = _json(ref.path, f"meta_artifacts/{entry.id}/weights_summary.json")
    tracker = ExperimentTracker(
        f"sqlite://{tmp_path / 'tracker'}", system_metrics=False
    )
    experiment = tracker.start_experiment()
    tracker.end_experiment()
    tracker.link_to_model(ref, experiment)
    tracker.backend.close()
    assert entry in ref.read().metadata
    assert _json(ref.path, f"meta_artifacts/{entry.id}/weights_summary.json") == summary

    weight, bias = summary["layers"]
    counts = weight.pop("counts")
    assert counts[0] == counts[-1] == 1
    assert sum(counts) == 2
    assert weight == {
        "name": "0.weight",
        "parameters": 2,
        "shape": [1, 2],
        "min": -2,
        "max": 4,
        "mean": 1,
        "std": 3,
    }
    assert bias == {
        "name": "0.bias",
        "parameters": 1,
        "shape": [1],
        "min": 0.25,
        "max": 0.25,
        "mean": 0.25,
        "std": 0,
        "counts": [1],
    }


def test_nonfinite_weights(artifact_path: str, torch_project: LocalProject) -> None:
    model = nn.Linear(2, 1)
    with torch.no_grad():
        model.weight.copy_(torch.tensor([[2.0, torch.inf]]))
        model.bias.fill_(torch.nan)
    ref = save_torch(model, torch.ones(2, 2), path=artifact_path)
    entry = next(
        m
        for m in ref.read().metadata
        if "luml.ai::weights_summary:v1" in m.producer_tags
    )
    weight, bias = _json(ref.path, f"meta_artifacts/{entry.id}/weights_summary.json")[
        "layers"
    ]
    assert weight["parameters"] == 2
    assert weight["mean"] == 2
    assert weight["counts"] == [1]
    assert sum(bias["counts"]) == 0
    assert all(bias[key] is None for key in ("mean", "std", "min", "max"))


def test_weights_are_summarized_in_pieces(
    artifact_path: str, torch_project: LocalProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_distributions, "_CHUNK", 3)
    model = nn.Linear(4, 2)
    values = torch.tensor([[-8.0, 1.0, 2.0, 3.0], [4.0, 5.0, 6.0, 16.0]])
    with torch.no_grad():
        model.weight.copy_(values)
    ref = save_torch(model, torch.ones(2, 4), path=artifact_path)
    entry = next(
        m
        for m in ref.read().metadata
        if "luml.ai::weights_summary:v1" in m.producer_tags
    )
    weight = _json(ref.path, f"meta_artifacts/{entry.id}/weights_summary.json")[
        "layers"
    ][0]
    assert (weight["min"], weight["max"], sum(weight["counts"])) == (-8, 16, 8)
    assert weight["mean"] == pytest.approx(values.mean().item())
    assert weight["std"] == pytest.approx(values.std(correction=0).item())
    assert torch.equal(model.weight, values)


def _model_graph(ref: ModelReference) -> dict:
    tag = "luml.ai::model_graph:v1"
    assert tag not in ref.get_manifest()["producer_tags"]
    (entry,) = [item for item in ref.read().metadata if tag in item.producer_tags]
    return _json(ref.path, f"meta_artifacts/{entry.id}/model_graph.json")


def test_same_model_graph_in_both_formats(
    torch_project: LocalProject, artifact_path: str
) -> None:
    class Scale(nn.Module):
        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return x.sin() * 2

    class Block(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.scale = Scale()
            self.skip = nn.Identity()
            self.unused = nn.Linear(3, 3)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return self.scale(self.scale(x)) + self.skip(x)

    model = nn.Sequential(Block(), nn.Linear(3, 2)).eval()
    sample = torch.ones(1, 3)
    graph = _model_graph(save_torch(model, sample, path=artifact_path))
    exported = save_torch(model, sample, path=artifact_path, format="exported")
    assert _model_graph(exported) == graph
    assert graph["modules"]["0"] == "Block"
    assert graph["nodes"] == [
        {"id": "input", "type": "input"},
        {"id": "0.scale", "type": "Scale", "module": "0.scale"},
        {"id": "0.scale_1", "type": "Scale", "module": "0.scale"},
        {"id": "0.skip", "type": "Identity", "module": "0.skip"},
        {"id": "add", "type": "add", "scope": "0"},
        {"id": "1", "type": "Linear", "module": "1"},
        {"id": "output", "type": "output"},
    ]
    assert graph["edges"] == [
        {"from": "input", "to": "0.scale", "shape": [1, 3]},
        {"from": "0.scale", "to": "0.scale_1", "shape": [1, 3]},
        {"from": "input", "to": "0.skip", "shape": [1, 3]},
        {"from": "0.scale_1", "to": "add", "shape": [1, 3]},
        {"from": "0.skip", "to": "add", "shape": [1, 3]},
        {"from": "add", "to": "1", "shape": [1, 3]},
        {"from": "1", "to": "output", "shape": [1, 2]},
    ]


def test_graph_attention_operations(
    torch_project: LocalProject, artifact_path: str
) -> None:
    class Attention(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.attn = nn.MultiheadAttention(4, 2, batch_first=True)

        def forward(self, x: torch.Tensor) -> tuple:
            output, weights = self.attn(x, x, x)
            return output + x, weights

    graph = _model_graph(
        save_torch(Attention(), torch.ones(2, 3, 4), path=artifact_path)
    )
    operations = [node for node in graph["nodes"] if node.get("scope") == "attn"]
    assert {"linear", "softmax"} <= {node["type"] for node in operations}
    assert not any("module" in node for node in graph["nodes"])
    assert {"id": "add", "type": "add", "scope": ""} in graph["nodes"]
    assert graph["edges"][-2]["shape"] == [2, 3, 4]
    assert graph["edges"][-1]["shape"] == [2, 3, 3]


def test_graph_root_leaf_and_mapping(
    torch_project: LocalProject, artifact_path: str
) -> None:
    ref = save_torch(
        PairModel(),
        {"left": torch.ones(2, 3), "right": torch.ones(2, 3)},
        path=artifact_path,
    )
    graph = _model_graph(ref)
    assert graph["nodes"] == [
        {"id": "left", "type": "input"},
        {"id": "right", "type": "input"},
        {"id": "PairModel", "type": "PairModel", "module": ""},
        {"id": "output_0", "type": "output"},
        {"id": "output_1", "type": "output"},
    ]
    assert [edge["from"] for edge in graph["edges"]] == [
        "left",
        "right",
        "PairModel",
        "PairModel",
    ]


@pytest.mark.parametrize("packaging", ["module", "exported"])
def test_failed_graph_keeps_model_and_weights(
    packaging: Literal["module", "exported"],
    torch_project: LocalProject,
    artifact_path: str,
) -> None:
    with patch(
        "luml.integrations.torch.packaging._graph.capture_graph",
        side_effect=RuntimeError("cannot trace"),
    ):
        ref = save_torch(
            nn.Linear(2, 2).eval(),
            torch.ones(2, 2),
            path=artifact_path,
            format=packaging,
        )
    tags = {tag for item in ref.read().metadata for tag in item.producer_tags}
    assert "luml.ai::weights_summary:v1" in tags
    assert "luml.ai::model_graph:v1" not in tags


def test_graph_shared_layer_paths(
    torch_project: LocalProject, artifact_path: str
) -> None:
    layer = nn.Linear(3, 3)
    model = nn.Sequential(layer, layer)
    graph = _model_graph(save_torch(model, torch.ones(2, 3), path=artifact_path))
    first, second = [node for node in graph["nodes"] if "module" in node]
    assert first["module"] == second["module"] == "0"
    assert first["id"] != second["id"]
    assert graph["edges"][1] == {
        "from": first["id"],
        "to": second["id"],
        "shape": [2, 3],
    }
