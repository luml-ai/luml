from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from lumlflow_kernel import models
from lumlflow_kernel.executor import CellError
from lumlflow_kernel.publish import export_model
from tests.helpers.kernel import make_kernel, run
from tests.helpers.models import STUB_MODEL, STUB_MODEL_MODULE

# Writes a minimal `.luml` file into the run's scratch directory, indented
# to sit in a cell's `materialize` body.
_WRITE_BUNDLE = textwrap.indent(
    textwrap.dedent(
        """\
        import io, tarfile

        with tarfile.open("ridge.luml", "w") as archive:
            body = b"{}"
            member = tarfile.TarInfo("manifest.json")
            member.size = len(body)
            archive.addfile(member, io.BytesIO(body))"""
    ),
    " " * 12,
)


def test_a_dict_declared_as_a_model_fails_the_run_and_says_what_to_return(
    tmp_path: Path,
) -> None:
    kernel, _ = make_kernel(tmp_path)

    record = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"model": {"coef": [0.4, 1.2], "intercept": 0.1}}
        """,
        produces={"model": "model"},
    )

    assert record["state"] == "failed"
    assert "outputs" not in record or not record["outputs"]
    assert "traceback" not in record["error"]
    assert record["error"]["message"] == (
        "`model` is declared as a `model`, but the cell returned a `dict` "
        "(module `builtins`), which LUML cannot package. a `model` output must "
        "be the fitted model object itself from one of catboost, langgraph, "
        "lightgbm, onnx, sklearn, torch, transformers, xgboost, returned as is "
        "(or the `ModelReference` that `ctx.tracker.log_model` returns), not a "
        "dict of weights, arrays or a wrapper around it. return the fitted "
        "model, or declare the output as `asset` if it is not meant to be "
        "uploaded to LUML"
    )


def test_the_same_dict_declared_as_an_asset_is_stored(tmp_path: Path) -> None:
    kernel, _ = make_kernel(tmp_path)

    record = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"weights": {"coef": [0.4, 1.2], "intercept": 0.1}}
        """,
        produces={"weights": "asset"},
    )

    assert record["state"] == "succeeded"


def test_a_model_of_a_flavor_luml_packages_is_stored(tmp_path: Path) -> None:
    kernel, _ = make_kernel(tmp_path)

    record = run(
        kernel,
        f"""
        def materialize(self, ctx):
            return {{"model": {STUB_MODEL}}}
        """,
        produces={"model": "model"},
    )

    assert record["state"] == "succeeded"
    stored = kernel.executor.value(
        record["outputs"]["model"]["value_ref"], record["outputs"]["model"]["kind"]
    )
    assert type(stored).__module__ == STUB_MODEL_MODULE


def test_a_luml_file_returned_as_a_model_is_stored_and_published_as_it_is(
    tmp_path: Path,
) -> None:
    kernel, _ = make_kernel(tmp_path)
    record = run(
        kernel,
        f"""
        def materialize(self, ctx):
            from pathlib import Path
{_WRITE_BUNDLE}
            return {{"model": Path("ridge.luml")}}
        """,
        produces={"model": "model"},
    )
    assert record["state"] == "succeeded", record.get("error")
    output = record["outputs"]["model"]
    assert (output["kind"], output["filename"]) == ("file", "ridge.luml")
    destination = tmp_path / "bundle.luml"

    exported = export_model(
        kernel.executor,
        value_ref=output["value_ref"],
        kind=output["kind"],
        destination=str(destination),
    )

    assert exported == {
        "path": str(destination),
        "flavor": None,
        "size": destination.stat().st_size,
    }
    assert models.is_bundle(destination)


def test_a_model_reference_is_stored_as_the_luml_file_it_names(
    tmp_path: Path,
) -> None:
    pytest.importorskip("luml.artifacts.model")
    kernel, _ = make_kernel(tmp_path)

    record = run(
        kernel,
        f"""
        def materialize(self, ctx):
            from luml.artifacts.model import ModelReference
{_WRITE_BUNDLE}
            return {{"model": ModelReference("ridge.luml")}}
        """,
        produces={"model": "model"},
    )

    assert record["state"] == "succeeded", record.get("error")
    output = record["outputs"]["model"]
    assert (output["kind"], output["filename"]) == ("file", "ridge.luml")


def test_a_file_that_is_not_a_luml_bundle_fails_a_model_output(
    tmp_path: Path,
) -> None:
    kernel, _ = make_kernel(tmp_path)

    record = run(
        kernel,
        """
        def materialize(self, ctx):
            from pathlib import Path

            Path("ridge.luml").write_bytes(b"WEIGHTS")
            return {"model": Path("ridge.luml")}
        """,
        produces={"model": "model"},
    )

    assert record["state"] == "failed"
    assert record["error"]["message"].startswith(
        "`model` is declared as a `model`, but the cell returned `ridge.luml`, "
        "which is not a model luml packaged"
    )


def test_publishing_a_stored_value_luml_cannot_package_says_to_rerun(
    tmp_path: Path,
) -> None:
    # Stored before runs checked `model` outputs: the kernel publishes by
    # value, so an `asset` run stands in for it.
    kernel, _ = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"model": {"coef": [0.4, 1.2]}}
        """,
        produces={"model": "asset"},
    )

    with pytest.raises(CellError) as raised:
        export_model(
            kernel.executor,
            value_ref=record["outputs"]["model"]["value_ref"],
            kind=record["outputs"]["model"]["kind"],
            destination=str(tmp_path / "bundle.luml"),
        )

    message = str(raised.value)
    assert message.startswith(
        "this output's stored value is a `dict` (module `builtins`), which LUML "
        "cannot package."
    )
    assert "declare the output as `asset`" in message
    assert message.endswith(". re-run the cell after fixing it")
    assert "flavor=" not in message


def test_the_kernels_flavor_table_matches_the_sdks() -> None:
    tracker = pytest.importorskip("luml.experiments.tracker")

    assert models.MODULE_PREFIX_TO_FLAVOR == {
        prefix: flavor
        for prefix, flavor in tracker._MODULE_PREFIX_TO_FLAVOR.items()
        if flavor not in models.PREPACKAGED_FLAVORS
    }
    assert models.PREPACKAGED_FLAVORS <= set(tracker._MODULE_PREFIX_TO_FLAVOR.values())


@pytest.mark.parametrize(
    ("module", "flavor"),
    [
        ("onnx.onnx_ml_pb2", "onnx"),
        ("onnx", "onnx"),
        ("transformers.pipelines.text_classification", "transformers"),
        ("onnxruntime.capi.onnxruntime_inference_collection", None),
        ("sklearnex.linear_model", None),
    ],
)
def test_a_flavor_is_told_by_the_package_and_not_by_a_longer_name(
    module: str, flavor: str | None
) -> None:
    value = type("Model", (), {"__module__": module})()

    assert models.flavor_of(value) == flavor


@pytest.mark.parametrize(
    ("name", "module", "flavor", "how"),
    [
        (
            "Agent",
            "pydantic_ai.agent",
            "pydantic_ai",
            "build it in a function, package it with "
            '`ctx.tracker.log_model(make_model, flavor="pydantic_ai")`',
        ),
        (
            "Predict",
            "dspy.predict.predict",
            "dspy",
            "build it in a function, package it with "
            '`ctx.tracker.log_model(make_model, flavor="dspy")`',
        ),
        (
            "Functional",
            "keras.src.models.functional",
            "keras",
            "package it with "
            '`ctx.tracker.log_model(model, inputs=sample, flavor="keras")`, '
            "where `sample` is a batch of arrays or tensors",
        ),
    ],
)
def test_a_model_of_a_flavor_packaged_in_the_cell_says_how_to_package_it(
    tmp_path: Path, name: str, module: str, flavor: str, how: str
) -> None:
    kernel, _ = make_kernel(tmp_path)

    record = run(
        kernel,
        f"""
        def materialize(self, ctx):
            model = type("{name}", (), {{"__module__": "{module}"}})()
            return {{"model": model}}
        """,
        produces={"model": "model"},
    )

    assert record["state"] == "failed"
    assert record["error"]["message"] == (
        f"`model` is declared as a `model`, but the cell returned a `{name}` "
        f"(module `{module}`), a `{flavor}` model, which is a flavor that must be "
        f"packaged in the cell. {how} (the cell also "
        "declares an `experiment` output) and return the `ModelReference` "
        "that call returns"
    )
