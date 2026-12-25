from pathlib import Path

import pytest
from onnx import ModelProto, TensorProto, helper, numpy_helper


@pytest.fixture
def onnx_model() -> ModelProto:
    import numpy as np

    graph = helper.make_graph(
        [helper.make_node("Add", ["features", "offset"], ["prediction"])],
        "addition",
        [helper.make_tensor_value_info("features", TensorProto.FLOAT, ["examples", 2])],
        [
            helper.make_tensor_value_info(
                "prediction", TensorProto.FLOAT, ["examples", 2]
            )
        ],
        [numpy_helper.from_array(np.array([2, 3], dtype=np.float32), "offset")],
    )
    return helper.make_model(
        graph, opset_imports=[helper.make_opsetid("", 18)], ir_version=10
    )


@pytest.fixture
def onnx_path(onnx_model: ModelProto, tmp_path: Path) -> Path:
    import onnx

    path = tmp_path / "model.onnx"
    onnx.save_model(onnx_model, path)
    return path
