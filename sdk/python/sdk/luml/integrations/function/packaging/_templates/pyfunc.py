from collections.abc import Mapping

import cloudpickle
from fnnx.utils import to_thread
from fnnx.variants.pyfunc import PyFunc


class FunctionFunc(PyFunc):
    def warmup(self) -> None:
        path = self.fnnx_context.get_filepath("_luml_function.pkl")
        if path is None:
            raise ValueError("packaged function not found in fnnx context")
        with open(path, "rb") as file:
            self.predict, load = cloudpickle.load(file)
        self.state = load(self.fnnx_context) if load is not None else None

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        outputs = self.predict(inputs, self.state)
        if not isinstance(outputs, Mapping):
            raise TypeError("predict must return a mapping of output names to values")
        return dict(outputs)

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        return await to_thread(
            self.fnnx_context.executor, self.compute, inputs, dynamic_attributes
        )
