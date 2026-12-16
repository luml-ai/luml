import inspect
import json
import os
import shutil
import sys
import tarfile
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal
from warnings import warn

import cloudpickle
import dspy
import orjson
from fnnx.extras.builder import PyfuncBuilder
from fnnx.extras.pydantic_models.manifest import Var

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.dspy.packaging._templates.pyfunc import (
    DSPyFunc,
    fields_model,
    output_schema,
    signature_for,
)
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


# shorter values are placeholders, not credentials, and match unrelated text
_MIN_SECRET_LENGTH = 8


def _is_secret_name(name: object, header: bool) -> bool:
    normalized = str(name).lower().replace("-", "_")
    # provider fields such as azure_ad_token, aws_session_token or vertex_credentials
    if normalized == "token" or normalized.endswith("_token"):
        return True
    parts = (
        "api_key",
        "apikey",
        "secret",
        "password",
        "authorization",
        "credential",
        "access_key",
        "private_key",
        "subscription_key",
        "cookie",
    )
    # custom auth headers, e.g. X-Auth-Token, X-Goog-Api-Key, Ocp-Apim-Subscription-Key
    if header:
        parts += ("key", "token", "auth")
    return any(part in normalized for part in parts)


def _collect(value: Any, secrets: set[str]) -> None:  # noqa: ANN401
    if isinstance(value, str) and value:
        secrets.add(value)
    elif isinstance(value, dict):
        for item in value.values():
            _collect(item, secrets)
    elif isinstance(value, list | tuple):
        for item in value:
            _collect(item, secrets)


def _without_secrets(
    value: Any,  # noqa: ANN401
    secrets: set[str],
    header: bool = False,
) -> Any:  # noqa: ANN401
    if isinstance(value, dict):
        result = {}
        for name, item in value.items():
            if _is_secret_name(name, header):
                _collect(item, secrets)
                continue
            result[name] = _without_secrets(
                item, secrets, "header" in str(name).lower()
            )
        return result
    if isinstance(value, list | tuple):
        return [_without_secrets(item, secrets) for item in value]
    return value


def _strings(value: Any) -> Iterator[str]:  # noqa: ANN401
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield from _strings(name)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _contains_secret(name: str, content: bytes, secrets: set[str]) -> bool:
    if any(secret.encode() in content for secret in secrets):
        return True
    if not name.endswith(".json"):
        return False
    # escaping hides a secret from a byte search; decoding restores it
    return any(
        secret in text for text in _strings(json.loads(content)) for secret in secrets
    )


def save_dspy(  # noqa: C901
    program: dspy.Module | Callable[[], dspy.Module] | str,
    *,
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
    With ``extra_code_modules="auto"`` the calling script is bundled only when the
    program is restored from it. In that case, protect packaging code with an
    ``if __name__ == "__main__":`` guard, because the script is imported at
    runtime, where the luml SDK is not installed by default.
    Arguments after ``program`` are keyword-only.
    """
    if isinstance(env_vars, str):
        raise TypeError("env_vars must be a list of names, got a string")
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
    input_model = fields_model("Input", signature.input_fields)
    output_model = fields_model("Output", signature.output_fields)
    secrets = {os.environ[name] for name in env_vars or [] if os.environ.get(name)}
    lm = dspy.settings.lm
    predictors = instance.predictors()
    # inspect kwargs too: DSPy's own dump_state omits api_key before we can record it
    for model in [lm, *[predictor.lm for predictor in predictors]]:
        if model is not None:
            _without_secrets(model.kwargs, secrets)
    # call options set on a predictor are rebuilt from the bundled code at runtime
    for predictor in predictors:
        _without_secrets(predictor.get_config(), secrets)
    lm_state = _without_secrets(lm.dump_state(), secrets) if lm is not None else None
    state = instance.dump_state()
    # only LM settings are filtered by name; demos keep their fields
    for predictor_state in (
        [state] if isinstance(instance, dspy.Predict) else state.values()
    ):
        if isinstance(predictor_state, dict) and predictor_state.get("lm"):
            predictor_state["lm"] = _without_secrets(predictor_state["lm"], secrets)
    secrets = {secret for secret in secrets if len(secret) >= _MIN_SECRET_LENGTH}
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
    add_native_io(builder, input_model, output_schema(output_model), "prediction")
    factory_module = inspect.getmodule(factory) if factory is not None else None
    add_dependencies(
        builder,
        dependencies,
        extra_dependencies,
        None,
        default_packages=["dspy", "cloudpickle", "pydantic"],
    )
    # the script is imported at runtime only when the program is restored from it
    program_module = program_path.split("::", 1)[0] if program_path else None
    main_file = getattr(sys.modules.get("__main__"), "__file__", None)
    include_main = bool(main_file and program_module == Path(main_file).stem)
    add_local_modules(builder, extra_code_modules, include_main=include_main)
    for name in env_vars or []:
        builder.add_env_var(
            Var(name=name, description="", tags=["dataforce.studio::runtime_secret:v1"])
        )
    with tempfile.TemporaryDirectory() as directory:
        state_path = Path(directory) / "program.json"
        # DSPy's own encoder: demos may hold enums, dates or UUIDs
        state_path.write_bytes(orjson.dumps(state))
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
                    if _contains_secret(member.name, file.read(), secrets):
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
