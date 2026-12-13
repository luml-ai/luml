import copy
import inspect
import json
import os
import shutil
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal
from warnings import warn

import cloudpickle
import dspy
from fnnx.extras.builder import PyfuncBuilder
from fnnx.extras.pydantic_models.manifest import Var
from pydantic import create_model

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.dspy.packaging._templates.pyfunc import DSPyFunc, signature_for
from luml.utils.deps import add_local_modules, has_dependency
from luml.utils.imports import dyn_import, get_object_path, get_version
from luml.utils.packaging import add_dependencies, add_native_io
from luml.utils.time import get_epoch


class _FactoryPickler(cloudpickle.CloudPickler):
    def reducer_override(self, obj: object) -> Any:  # noqa: ANN401
        if isinstance(obj, dspy.BaseLM):
            raise ValueError(
                "Factories must not capture language models; configure them "
                "separately with dspy.configure and declare runtime secrets."
            )
        return super().reducer_override(obj)


def _without_secrets(value: Any, secrets: set[str]) -> Any:  # noqa: ANN401
    if isinstance(value, dict):
        result = {}
        for name, item in value.items():
            normalized = str(name).lower().replace("-", "_")
            if any(
                part in normalized
                for part in (
                    "api_key",
                    "apikey",
                    "secret",
                    "password",
                    "authorization",
                    "credential",
                )
            ) or normalized in {"token", "access_token", "refresh_token"}:
                if isinstance(item, str) and item:
                    secrets.add(item)
                continue
            result[name] = _without_secrets(item, secrets)
        return result
    if isinstance(value, list | tuple):
        return [_without_secrets(item, secrets) for item in value]
    return value


def save_dspy(  # noqa: C901
    program: dspy.Module | Callable[[], dspy.Module] | str,
    path: str | None = None,
    dependencies: Literal["default", "all"] | list[str] = "default",
    extra_dependencies: list[str] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = "auto",
    env_vars: list[str] | None = None,
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package a typed DSPy program and its optimized JSON state.

    Pass an import path (``module::program``), an importable module-level program,
    or a zero-argument factory. Factories travel by value; their local imports
    travel through ``extra_code_modules``. Factories must not capture LM objects.
    Configure the LM separately before saving. API keys are supplied by runtime
    environment variables listed in ``env_vars``. Custom LMs must implement DSPy's
    JSON ``dump_state`` / ``load_state`` protocol and be importable at runtime.
    """
    path = path or f"dspy_model_{get_epoch()}.luml"
    if isinstance(dependencies, list):
        warn(
            "Overwriting dependencies may omit runtime packages; prefer "
            "extra_dependencies instead.",
            stacklevel=2,
        )
        if not has_dependency(dependencies, "fnnx"):
            warn("The provided dependencies do not contain fnnx", stacklevel=2)
    program_path = program if isinstance(program, str) else None
    restored = dyn_import(program) if isinstance(program, str) else program
    factory = None
    if isinstance(restored, dspy.Module):
        instance = restored
        if program_path is None:
            _, program_path = get_object_path(instance)
    elif callable(restored):
        factory = restored
        instance = factory()
        if not isinstance(instance, dspy.Module):
            raise TypeError("Factory did not return a DSPy Module")
    else:
        raise TypeError("program must be a DSPy Module, import path, or factory")
    signature = signature_for(instance)
    input_model = create_model(
        "Input",
        **{
            name: (field.annotation, copy.deepcopy(field))
            for name, field in signature.input_fields.items()
        },
    )  # ty: ignore[no-matching-overload]
    output_model = create_model(
        "Output",
        **{
            name: (field.annotation, copy.deepcopy(field))
            for name, field in signature.output_fields.items()
        },
    )  # ty: ignore[no-matching-overload]
    secrets = {os.environ[name] for name in env_vars or [] if os.environ.get(name)}
    lm = dspy.settings.lm
    # inspect kwargs too: DSPy's own dump_state omits api_key before we can record it
    for model in [lm, *[predictor.lm for predictor in instance.predictors()]]:
        if model is not None:
            _without_secrets(model.kwargs, secrets)
    lm_state = _without_secrets(lm.dump_state(), secrets) if lm is not None else None
    state = _without_secrets(instance.dump_state(), secrets)
    builder = PyfuncBuilder(
        DSPyFunc,
        model_name=manifest_model_name,
        model_description=manifest_model_description,
        model_version=manifest_model_version,
    )
    builder.set_producer_info(
        name=FNNX_PRODUCER_NAME,
        version=get_version("luml"),
        tags=["luml.ai::dspy:v1", "luml.ai::kind_llm:v1"]
        + (manifest_extra_producer_tags or []),
    )
    builder.set_extra_values({"program_path": program_path, "lm_state": lm_state})
    add_native_io(builder, input_model, output_model, "prediction")
    factory_module = inspect.getmodule(factory) if factory is not None else None
    add_dependencies(
        builder,
        dependencies,
        extra_dependencies,
        None,
        default_packages=["dspy", "cloudpickle", "pydantic"],
    )
    add_local_modules(builder, extra_code_modules, include_main=bool(program_path))
    for name in env_vars or []:
        builder.add_env_var(
            Var(name=name, description="", tags=["dataforce.studio::runtime_secret:v1"])
        )
    with tempfile.TemporaryDirectory() as directory:
        state_path = Path(directory) / "program.json"
        state_path.write_text(json.dumps(state))
        builder.add_file(str(state_path), target_path="program.json")
        if factory is not None:
            registered = cloudpickle.list_registry_pickle_by_value()
            register = (
                factory_module is not None and factory_module.__name__ not in registered
            )
            try:
                if register:
                    cloudpickle.register_pickle_by_value(factory_module)
                factory_path = Path(directory) / "factory.pkl"
                with factory_path.open("wb") as file:
                    _FactoryPickler(file).dump(factory)
            finally:
                if register:
                    cloudpickle.unregister_pickle_by_value(factory_module)
            builder.add_file(str(factory_path), target_path="factory.pkl")
        artifact = Path(directory) / "program.luml"
        builder.save(str(artifact))
        with tarfile.open(artifact) as archive:
            for member in archive.getmembers():
                if member.isfile():
                    file = archive.extractfile(member)
                    assert file is not None
                    content = file.read()
                    if any(secret.encode() in content for secret in secrets):
                        raise ValueError(
                            "Program code or state contains a configured secret. "
                            "Read secrets from runtime environment variables instead."
                        )
        # copy only a validated archive, keeping existing output intact on failure
        destination = Path(path).absolute()
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as file:
            temporary_output = file.name
        try:
            shutil.copyfile(artifact, temporary_output)
            os.replace(temporary_output, destination)
        finally:
            Path(temporary_output).unlink(missing_ok=True)
    return ModelReference(path)
