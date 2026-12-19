from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fnnx.extras.builder import OnnxBuilder, PyfuncBuilder
from luml import ModelCardBuilder
from luml.artifacts._base import append_members
from luml.artifacts.model import ModelReference
from luml.utils.packaging import append_reference_profile


def build_artifact(
    builder: OnnxBuilder | PyfuncBuilder,
    card: ModelCardBuilder,
    *,
    metrics: dict[str, Any] | None = None,
    reference_profile: dict[str, Any] | None = None,
) -> bytes:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "model.luml"
        builder.save(str(path))
        if metrics is not None:
            # OnnxBuilder writes an empty meta.json and has no metadata callback.
            append_members(
                str(path), {"meta-falcon.json": json.dumps([metrics]).encode()}
            )
        if reference_profile is not None:
            append_reference_profile(str(path), reference_profile)
        ModelReference(str(path)).add_model_card(card)
        return path.read_bytes()


def save_artifact(artifact: bytes, path: str | Path | None) -> bytes:
    if path is not None:
        target = Path(path)
        with TemporaryDirectory(dir=target.parent) as directory:
            temporary = Path(directory) / "model.luml"
            temporary.write_bytes(artifact)
            temporary.replace(target)
    return artifact
