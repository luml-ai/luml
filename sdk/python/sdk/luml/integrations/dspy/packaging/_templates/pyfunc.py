import copy
import importlib
import json

import cloudpickle
import dspy
from fnnx.variants.pyfunc import PyFunc
from pydantic import BaseModel, create_model
from pydantic.fields import FieldInfo


def signature_for(program: dspy.Module) -> type[dspy.Signature]:
    signature = getattr(program, "signature", None)
    if signature is None:
        predictors = program.predictors()
        if len(predictors) == 1:
            signature = predictors[0].signature
    if not isinstance(signature, type) or not issubclass(signature, dspy.Signature):
        raise TypeError("DSPy Module must expose a typed signature")
    return signature


def _annotation(field: FieldInfo) -> object:
    # native reasoning is None when the provider returns no summary
    return (
        field.annotation | None
        if field.annotation is dspy.Reasoning
        else field.annotation
    )


def fields_model(name: str, fields: dict[str, FieldInfo]) -> type[BaseModel]:
    return create_model(
        name,
        **{
            field_name: (_annotation(field), copy.deepcopy(field))
            for field_name, field in fields.items()
        },
    )  # ty: ignore[no-matching-overload]


def output_schema(output_model: type[BaseModel]) -> dict:
    # the published schema follows the rules compute() serializes with
    return output_model.model_json_schema(mode="serialization", by_alias=False)


def dump_output(output_model: type[BaseModel], values: dict | dspy.Prediction) -> dict:
    # only declared fields: a prediction may also carry trajectories and tool data
    output = output_model.model_validate(
        {name: values.get(name) for name in output_model.model_fields}
    )
    # round_trip dumps DSPy types (e.g. Reasoning) as fields, not prompt text
    return output.model_dump(mode="json", by_alias=False, round_trip=True)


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
        self.input_model = fields_model("Input", signature.input_fields)
        self.output_model = fields_model("Output", signature.output_fields)

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        payload = self.input_model.model_validate(inputs["payload"])
        # context is thread-local and keeps independently loaded programs isolated
        with dspy.context(lm=self.lm):
            result = self.program(**dict(payload))
        # the prediction itself, not toDict(): that dumps nested models by field name
        return {"prediction": dump_output(self.output_model, result)}

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        from fnnx.utils import to_thread

        return await to_thread(
            self.fnnx_context.executor, self.compute, inputs, dynamic_attributes
        )
