from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy import sparse

from luml.utils.packaging import normalize_inputs, resolve_dtype


@pytest.mark.parametrize(
    ("dtype", "expected"),
    [
        (pd.Int64Dtype(), "int"),
        (pd.UInt32Dtype(), "int"),
        (pd.Float64Dtype(), "float"),
        (pd.StringDtype(), "str"),
        (pd.CategoricalDtype([1, 2]), "str"),
        (pd.BooleanDtype(), "str"),
        (pd.DatetimeTZDtype(tz="UTC"), "str"),
        (np.dtype("float32"), "float"),
        (np.dtype("int32"), "int"),
        (np.dtype("object"), "str"),
    ],
)
def test_resolve_dtype(dtype: Any, expected: str) -> None:  # noqa: ANN401
    assert resolve_dtype(dtype) == expected


def test_normalize_sparse_inputs() -> None:
    matrix = sparse.csr_matrix([[1, 0], [0, 2]])
    result, names, categories = normalize_inputs(matrix, "native")
    assert result is matrix
    assert names == ["x0", "x1"]
    assert categories == {}
    with pytest.raises(ValueError, match="Sparse requires"):
        normalize_inputs(matrix, "unified")


@pytest.mark.parametrize("mode", ["default", "all", ["explicit==1"]])
def test_dependency_defaults_are_supplied_by_integration(
    mode: str | list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from luml.utils.packaging import add_dependencies

    builder = Mock()
    monkeypatch.setattr("luml.utils.packaging.get_version", lambda name: "1.2.3")
    monkeypatch.setattr(
        "luml.utils.packaging.find_dependencies",
        lambda: (["detected==2"], ["helpers.py"]),
    )
    add_dependencies(
        builder, mode, ["extra==3"], "auto", default_packages=["cloudpickle"]
    )
    actual = [call.args[0] for call in builder.add_runtime_dependency.call_args_list]
    expected = {"default": ["cloudpickle==1.2.3"], "all": ["detected==2"]}
    assert actual == (expected[mode] if isinstance(mode, str) else mode) + ["extra==3"]
    assert builder.add_fnnx_runtime_dependency.call_count == (mode == "default")
    builder.add_module.assert_called_once_with("helpers.py")
