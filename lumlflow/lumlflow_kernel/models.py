"""What a `model` output may hold: a value LUML can package.

That is a fitted model from a library luml has a flavor for, told apart the
way the SDK tells it, by the module its type lives in, or a model luml already
packaged: the `ModelReference` that `ctx.tracker.log_model` returns, or a
`pathlib.Path` to a `.luml` file. Stdlib only, so a run checks its outputs
even where `luml` is not installed.
"""

from __future__ import annotations

import tarfile
from pathlib import Path, PurePath
from typing import Any

# Mirrors `luml.experiments.tracker._MODULE_PREFIX_TO_FLAVOR` but for
# `PREPACKAGED_FLAVORS`; a test keeps the two in step.
MODULE_PREFIX_TO_FLAVOR: dict[str, str] = {
    "sklearn": "sklearn",
    "xgboost": "xgboost",
    "lightgbm": "lightgbm",
    "catboost": "catboost",
    "langgraph": "langgraph",
    "torch": "torch",
    "transformers": "transformers",
    "onnx": "onnx",
}

# SDK flavors a run does not package from the returned object itself: an
# agent or program is rebuilt from importable code or a factory, and a keras
# model needs a sample of arrays or tensors, where a run has only dataframes to
# offer. The cell returns the `ModelReference` that `ctx.tracker.log_model` gives.
PREPACKAGED_FLAVORS: frozenset[str] = frozenset({"dspy", "keras", "pydantic_ai"})

BUNDLE_SUFFIX = ".luml"


def flavor_of(value: Any) -> str | None:
    module = type(value).__module__ or ""
    for prefix, flavor in MODULE_PREFIX_TO_FLAVOR.items():
        if module == prefix or module.startswith(prefix + "."):
            return flavor
    return None


def bundle_path(value: Any) -> Path | None:
    """The `.luml` file a value names, or None when it names none."""
    for cls in type(value).__mro__:
        if cls.__name__ == "ModelReference" and cls.__module__.startswith("luml."):
            return Path(str(value.path))
    if isinstance(value, PurePath) and value.suffix.lower() == BUNDLE_SUFFIX:
        return Path(value)
    return None


def is_bundle(path: Path) -> bool:
    """Whether `path` is a model luml packaged: a tar holding `manifest.json`."""
    try:
        with tarfile.open(path, "r") as archive:
            archive.getmember("manifest.json")
    except (OSError, tarfile.TarError, KeyError):
        return False
    return True


def unpackageable(subject: str, value: Any) -> str:
    """Why `value` cannot be a `model` output, and what to do instead.

    `subject` leads into the value, as in "`model` is declared as a `model`,
    but the cell returned".
    """
    kind = type(value)
    for flavor in sorted(PREPACKAGED_FLAVORS):
        # each of these flavors is also the module prefix its objects live under
        if (kind.__module__ or "").startswith(flavor):
            how = (
                "package it with `ctx.tracker.log_model(model, inputs=sample, "
                f'flavor="{flavor}")`, where `sample` is a batch of arrays or tensors'
                if flavor == "keras"
                else "build it in a function, package it with "
                f'`ctx.tracker.log_model(make_model, flavor="{flavor}")`'
            )
            return (
                f"{subject} a `{kind.__qualname__}` (module `{kind.__module__}`), "
                f"a `{flavor}` model, which is a flavor that must be packaged in "
                f"the cell. {how} (the cell also declares an `experiment` output) "
                "and return the `ModelReference` that call returns"
            )
    libraries = ", ".join(sorted(MODULE_PREFIX_TO_FLAVOR))
    return (
        f"{subject} a `{kind.__qualname__}` (module `{kind.__module__}`), which "
        "LUML cannot package. a `model` output must be the fitted model object "
        f"itself from one of {libraries}, returned as is (or the `ModelReference` "
        "that `ctx.tracker.log_model` returns), not a dict of weights, arrays or "
        "a wrapper around it. return the fitted model, or declare the "
        "output as `asset` if it is not meant to be uploaded to LUML"
    )


def broken_bundle(subject: str) -> str:
    """Why a file cannot be a `model` output. `subject` names the file."""
    return (
        f"{subject}, which is not a model luml packaged (a `.luml` file holding "
        "`manifest.json`). return the fitted model itself, or the "
        "`ModelReference` that `ctx.tracker.log_model` returns"
    )
