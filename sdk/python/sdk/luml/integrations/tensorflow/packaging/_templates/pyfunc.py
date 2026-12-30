import threading
from contextlib import suppress

import numpy as np
import tensorflow as tf
from fnnx.variants.pyfunc import SyncPyFunc


class TensorFlowFunc(SyncPyFunc):
    def warmup(self) -> None:
        context = self.fnnx_context
        accelerator = context.accelerator
        device = (
            accelerator
            if isinstance(accelerator, str)
            else getattr(accelerator, "accelerator", None)
        )
        if device not in ("cpu", "cuda"):
            raise ValueError("accelerator must be exactly 'cpu' or 'cuda'")

        # a shared process may have already initialized the runtime
        if device == "cpu":
            with suppress(RuntimeError):
                tf.config.set_visible_devices([], "GPU")
        else:
            gpus = tf.config.get_visible_devices("GPU")
            if not gpus:
                raise ValueError(
                    "CUDA requested but unavailable in this environment. "
                    "Install the GPU build of TensorFlow and make a GPU visible."
                )
            for gpu in gpus:
                with suppress(RuntimeError):
                    tf.config.experimental.set_memory_growth(gpu, True)

        self.device = "/GPU:0" if device == "cuda" else "/CPU:0"
        self._lock = threading.Lock()
        with tf.device(self.device):
            self.model = tf.saved_model.load(context.get_dirpath("model"))
            self.signature = self.model.signatures[context.get_value("signature")]

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        with self._lock, tf.device(self.device):
            tensors = {name: tf.convert_to_tensor(x) for name, x in inputs.items()}
            outputs = self.signature(**tensors)
            return {name: np.asarray(y.numpy()) for name, y in outputs.items()}
