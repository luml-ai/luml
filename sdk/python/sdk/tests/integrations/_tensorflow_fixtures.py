from pathlib import Path

import pytest

from tests.conftest import LocalProject


@pytest.fixture
def tensorflow_path(tmp_path: Path) -> str:
    return str(tmp_path / "model.luml")


@pytest.fixture
def tensorflow_project(local_project: LocalProject) -> LocalProject:
    local_project.write(
        {
            "local_tf.py": """
import tensorflow as tf

class Linear(tf.Module):
    def __init__(self, device=None):
        self.weight = tf.Variable([[1., 2.], [3., 4.]])
        self.bias = tf.Variable([3., 1.])
        self.device = device

    @tf.function
    def __call__(self, x):
        with tf.device(self.device):
            return x @ self.weight + self.bias
"""
        }
    )
    return local_project
