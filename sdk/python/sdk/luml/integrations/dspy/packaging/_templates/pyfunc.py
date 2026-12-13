import importlib
import json
from typing import Any

import cloudpickle
import dspy
from fnnx.variants.pyfunc import PyFunc
from pydantic import TypeAdapter, create_model


def signature_for(program: dspy.Module) -> type[dspy.Signature]:
    signature = getattr(program, "signature", None)
    if signature is None:
        predictors = program.predictors()
        if len(predictors) == 1:
            signature = predictors[0].signature
    if not isinstance(signature, type) or not issubclass(signature, dspy.Signature):
        raise TypeError("DSPy Module must expose a typed signature")
    return signature


class DSPyFunc(PyFunc):
    def warmup(self) -> None:
        program_path = self.fnnx_context.get_value("program_path")
        if program_path:
            module_name, object_name = program_path.split("::", 1)
            restored = getattr(importlib.import_module(module_name), object_name)
        else:
            with open(self.fnnx_context.get_filepath("factory.pkl"), "rb") as file:
                restored = cloudpickle.load(file)
        self.program = (
            restored.deepcopy() if isinstance(restored, dspy.Module) else restored()
        )
        if not isinstance(self.program, dspy.Module):
            raise TypeError("Restored program is not a DSPy Module")
        with open(self.fnnx_context.get_filepath("program.json")) as file:
            state = json.load(file)
        self.program.load_state(state, allow_unsafe_lm_state=True)
        lm_state = self.fnnx_context.get_value("lm_state")
        self.lm = (
            dspy.BaseLM.load_state(lm_state, allow_custom_lm_class=True)
            if lm_state is not None
            else None
        )
        signature = signature_for(self.program)
        self.input_model = create_model(
            "Input",
            **{
                name: (field.annotation, field)
                for name, field in signature.input_fields.items()
            },
        )  # ty: ignore[no-matching-overload]

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        payload = self.input_model.model_validate(inputs["payload"])
        # context is thread-local and keeps independently loaded programs isolated
        with dspy.context(lm=self.lm):
            result = self.program(**dict(payload))
        output = result.toDict() if isinstance(result, dspy.Prediction) else result
        return {
            "prediction": TypeAdapter(dict[str, Any]).dump_python(output, mode="json")
        }

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        from fnnx.utils import to_thread

        return await to_thread(
            self.fnnx_context.executor, self.compute, inputs, dynamic_attributes
        )
