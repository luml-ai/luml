from pathlib import Path

import pytest

from tests.conftest import LocalProject


@pytest.fixture
def keras_path(tmp_path: Path) -> str:
    return str(tmp_path / "keras.luml")


@pytest.fixture
def keras_project(local_project: LocalProject) -> LocalProject:
    local_project.write(
        {
            "local_keras.py": """
import os
import keras

class Scale(keras.layers.Layer):
    def build(self, shape):
        self.scale = self.add_weight(shape=(2,), initializer="ones")

    def call(self, x, training=None):
        backend = keras.backend.backend()
        if backend == "torch":
            import torch
            y = torch.square(x)
        elif backend == "jax":
            import jax.numpy as jnp
            y = jnp.square(x)
        else:
            import tensorflow as tf
            y = tf.square(x)
        if training is False and "CHECK_DEVICE" in os.environ:
            for tensor in (x, y, self.scale.value):
                if backend == "jax":
                    gpu = tensor.device.platform == "gpu"
                elif backend == "torch":
                    gpu = tensor.is_cuda
                else:
                    gpu = "GPU" in tensor.device
                assert gpu == (os.environ["CHECK_DEVICE"] == "cuda")
        return y * self.scale
""",
            "train.py": """
import keras

class Double(keras.layers.Layer):
    def call(self, x):
        return x * 2

@keras.saving.register_keras_serializable()
class Shift(keras.layers.Layer):
    def call(self, x):
        return x + 3

def activate(x):
    return keras.ops.square(x)

def custom_loss(y, pred):
    return y - pred

inputs = keras.Input((2,))
x = Double()(inputs)
x = Shift()(x)
x = keras.layers.Dense(2, activation=activate, kernel_initializer="ones")(x)
model = keras.Model(inputs, keras.layers.Lambda(lambda z: z - 1)(x))
model.compile(loss=custom_loss)
""",
        }
    )
    return local_project
